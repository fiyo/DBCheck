# -*- coding: utf-8 -*-
"""批次4接线：信创合规 HTML 静态节点。限定行区间 + 精确匹配，幂等。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

# 行号 -> (中文原文, key, 类型 text/html/title/ph)
W = [
 (13797,'🛡️ 信创合规态势','xc.title','text'),
 (13798,'加权合规率 · 生产/核心实例权重加倍','xc.weighted','text'),
 (13801,'对纳管实例做信创化程度盘点：国产（信创）占比、国外数据库待替换清单、库型分布。判定以权威默认清单为基准，可在「库型维护」中按库类型覆盖。','xc.desc','text'),
 (13805,'⬇ 报告(HTML)','xc.report_html','text'),
 (13806,'⬇ 报告(JSON)','xc.report_json','text'),
 (13807,'⚙ 库型维护（分类 + 国测）','xc.maintain','text'),
 (13816,'库型分布','xc.type_dist','text'),
 (13822,'判定','xc.judgment','text'),
 (13832,'国外数据库待替换清单','xc.foreign_list','text'),
 (13846,'候选替代 / 决策','xc.candidate','text'),
 (13856,'库型维护 · 信创分类 + 国测认证','xc.maintain_title','text'),
]
# 属性（在整个信创区间内按原文匹配）
PROPS = {}

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed=0
    for lineno, zh, key, typ in W:
        i=lineno-1
        if i>=len(lines): print('WARN OOR',lineno); continue
        line=lines[i]
        if zh not in line:
            print('SKIP 原文未找到 L%d %r'%(lineno,zh[:20])); continue
        attr='data-i18n-html' if typ=='html' else 'data-i18n'
        if attr+'="'+key+'"' in line: continue
        idx=line.index(zh); lt=line.rfind('<',0,idx); gt=line.find('>',lt)
        if 'data-i18n' in line[lt:gt]:
            print('SKIP 已有i18n L%d'%lineno); continue
        lines[i]=line[:gt]+' '+attr+'="'+key+'"'+line[gt:]
        changed+=1; print('OK L%d %r -> %s'%(lineno,zh[:20],key))
    IDX.write_text('\n'.join(lines),encoding='utf-8',newline='')
    print('TOTAL',changed)

if __name__=='__main__':
    main()
