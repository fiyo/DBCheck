# -*- coding: utf-8 -*-
"""批次3接线：拓扑巡检 / 驱动管理。限定行区间 + 中文原文精确匹配。幂等。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

CUSTOM = {
 # 拓扑
 '🔗 依赖连线管理':'topo.link_mgr','拓扑巡检 · Topology Inspection':'topo.title',
 '活的数字镜像':'topo.live_mirror','24 小时历史回放':'topo.replay24',
 '↻ 刷新实时':'topo.refresh','回放':'topo.replay','节点详情':'topo.node_detail',
 '源实例（发起方）':'topo.src_instance','目标实例（对端）':'topo.dst_instance',
 '连线语义':'topo.link_semantic','主从复制':'topo.replication','集群成员':'topo.cluster_member',
 '容灾 standby':'topo.dr_standby','应用依赖':'topo.app_dep',
 '+ 添加连线':'topo.add_link','已声明连线':'topo.declared_links',
 # 驱动管理
 '统一管理 24 类数据库的 JDBC 驱动（上传 / 删除 / 版本切换）':'drv.desc',
 '数据库/产品类型列表':'drv.type_list','请选择左侧类型':'drv.select_left',
 '驱动版本':'drv.version','驱动类':'drv.class','驱动 JAR 包':'drv.jar',
 '请选择左侧类型查看驱动':'drv.select_left_view','➕ 新增数据库/产品类型':'drv.add_type',
 '中文名':'drv.name_zh','英文名':'drv.name_en','驱动类（可选）':'drv.class_opt',
 '标准 JDBC 类型':'drv.standard','新增':'drv.add',
 '📤 上传 JDBC 驱动':'drv.upload_jar','驱动类（可选，留空用建议值）':'drv.class_recommend',
 '最大 200MB。上传后自动归档到 drivers/<db_type>/<version>/':'drv.jar_tip',
 '备注（可选）':'drv.remark','📤 上传':'drv.upload_btn',
}
PROPS = {
 '新增自定义类型':'drv.add_custom','查看/恢复已删除类型':'drv.recycle',
 '上传驱动 JAR':'drv.upload_jar','如 我的数据库':'drv.name_zh_ph','如 MyDB':'drv.en_name_ph',
 '如 com.example.jdbc.Driver':'drv.class_ph','小写字母/数字/下划线，如 mydb':'drv.id_ph',
 '如：来自官网下载':'drv.remark_ph','例如 8.0.33 / 21.7.0.0 / 42.7.3':'drv.ver_rule_ph',
 '例如 com.mysql.cj.jdbc.Driver':'drv.class_ph2','如：机房 A → 机房 B 异步复制':'topo.link_note_ph',
}
RANGES = {'拓扑巡检':(13677,13770),'驱动管理':(11050,11273)}

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed=0
    for name,(a,b) in RANGES.items():
        n=0
        for i in range(a-1,min(b,len(lines))):
            ln=lines[i]
            for zh,key in CUSTOM.items():
                token='>'+zh+'<'
                if token in ln and 'data-i18n="'+key+'"' not in ln:
                    idx=ln.index(token); lt=ln.rfind('<',0,idx); gt=ln.find('>',lt)
                    if 'data-i18n' in ln[lt:gt]: continue
                    ln=ln[:gt]+' data-i18n="'+key+'"'+ln[gt:]; n+=1
            for zh,key in PROPS.items():
                for attr,dk in [('placeholder','data-i18n'),('title','data-i18n-title')]:
                    pat=attr+'="'+zh+'"'
                    if pat in ln and dk+'="'+key+'"' not in ln:
                        ln=ln.replace(pat,dk+'="'+key+'" '+pat,1); n+=1
            if ln!=lines[i]: lines[i]=ln
        print(f'[{name}] wired {n}'); changed+=n
    IDX.write_text('\n'.join(lines),encoding='utf-8',newline='')
    print(f'TOTAL {changed}')

if __name__=='__main__':
    main()
