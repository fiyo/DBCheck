# -*- coding: utf-8 -*-
"""在指定界面行区间内，自动给"精确匹配现有 zh 键"的中文节点补 data-i18n。
复用现成键，零新增翻译。限定行区间 + 校验，可重复运行（幂等）。
"""
import sys, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'
sys.path.insert(0, str(ROOT))
from i18n import get_all_translations

rev = {}
for k, v in get_all_translations('zh').items():
    s = str(v).strip()
    if s and re.search(r'[\u4e00-\u9fff]', s) and len(s) <= 30:
        rev.setdefault(s, k)  # 首个（最稳定）

# 目标界面行区间
RANGES = {
 '巡检历史':(10184,10222),'SQL审核':(10222,10335),'备份页':(10603,10692),
 '容灾备份':(10692,10805),'APIKey':(10856,10924),'AI配置':(10935,11050),
 '驱动管理':(11050,11273),'安全自治':(13515,13602),'拓扑巡检':(13677,13770),
 '信创':(13772,14144),
}
tag_re = re.compile(r'(<([a-zA-Z][\w-]*))([^>]*>)([^<]*[\u4e00-\u9fff][^<]*)(</\2>)')
attr_re = re.compile(r'(title|placeholder)="([^"]*[\u4e00-\u9fff][^"]*)"')

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed = 0
    for name,(a,b) in RANGES.items():
        n = 0
        for i in range(a-1, min(b,len(lines))):
            ln = lines[i]
            # 文本节点
            def repl_tag(m):
                nonlocal n
                tag, attrs, text = m.group(2), m.group(3), m.group(4).strip()
                if 'data-i18n' in attrs or tag in ('script','style') or '{{' in text:
                    return m.group(0)
                key = rev.get(text)
                if not key:
                    return m.group(0)
                n += 1
                return m.group(1) + attrs + ' data-i18n="' + key + '">' + m.group(4) + m.group(5)
            newln = tag_re.sub(repl_tag, ln)
            # 属性节点（title/placeholder）
            def repl_attr(m):
                nonlocal n
                attr, val = m.group(1), m.group(2)
                if '{{' in val or val not in rev:
                    return m.group(0)
                key = rev[val]
                n += 1
                if attr == 'title':
                    return 'data-i18n-title="' + key + '" title="' + val + '"'
                else:
                    return 'data-i18n="' + key + '" placeholder="' + val + '"'
            newln = attr_re.sub(repl_attr, newln)
            if newln != ln:
                lines[i] = newln
        print(f'[{name}] auto-wired {n}')
        changed += n
    IDX.write_text('\n'.join(lines), encoding='utf-8', newline='')
    print(f'TOTAL auto-wired {changed}')

if __name__ == '__main__':
    main()
