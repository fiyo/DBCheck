# -*- coding: utf-8 -*-
"""批次2接线：用本批新建的语义键给指定界面中文节点补 data-i18n。
限定行区间 + 中文原文精确匹配。可重复运行（幂等）。
"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

# 中文原文 -> 新键（仅文本节点；placeholder/title 用带前缀的键见 PROPS）
CUSTOM = {
 '受控执行 · 回滚生成':'audit.controlled_exec',
 '解析、规则校验、风险评分与执行计划分析':'audit.desc',
 '目标实例（执行/计划分析必选）':'audit.target_req',
 '-- 不指定实例 --':'audit.no_instance',
 '待审核 SQL（支持多条，以分号分隔）':'audit.sql_input',
 '开始审核':'audit.start',
 'MVP3 支持：只读分析 + 受控执行 + 回滚生成':'audit.mvp3',
 '写操作工单':'audit.write_ticket',
 'WriteGate 审批':'audit.writegate',
 '高危写操作提交后进入待审批，通过后方可执行':'audit.writegate_tip',
 '-- 选择写操作类型 --':'audit.select_wtype',
 '-- 选择实例 --':'audit.select_instance',
 '提交工单（待审批）':'audit.submit_ticket',
 '高危写操作，提交后进入 SQL 审计待审批，审批通过后方可执行':'audit.submit_tip',
 '+ 新增规则':'audit.add_rule',
 '在线调整 SQL 审核规则、风险等级与执行策略':'audit.rules_tip',
 '环境':'audit.env','生产 prod':'audit.env_prod','测试 test':'audit.env_test','开发 dev':'audit.env_dev',
 # 备份页
 '备份范围':'bak.scope','全库':'bak.full','仅结构':'bak.schema_only','指定表':'bak.tables',
 '表名（逗号分隔）':'bak.table_names','执行模式:':'bak.exec_mode','容器名/ID:':'bak.container',
 'docker exec 容器名 mysqldump':'bak.docker_hint','选择实例后加载':'bak.select_instance_load',
 # 容灾
 '未验证':'dr.unverified','调度':'dr.schedule','下次执行':'dr.next_run','计划名称':'dr.plan_name',
 '文件 / 目录':'dr.file_dir','选择数据源（可选）':'dr.select_ds','源路径':'dr.src_path',
 '排除（逗号分隔）':'dr.exclude','调度（cron，留空=手动）':'dr.cron','保留天数':'dr.retention',
 # APIKey
 '仅显示一次':'apikey.once','curl 命令示例':'apikey.curl_example',
 '替换 <KEY> 为实际 Key：':'apikey.replace_key','健康检查':'apikey.health',
 '触发巡检（同步等待结果）':'apikey.inspect_sync','异步巡检 + 查询结果':'apikey.inspect_async',
 'SSH 跳板巡检':'apikey.ssh_inspect','支持的 db_type':'apikey.db_types','可选参数':'apikey.optional',
 # AI
 '个性化优化建议':'ai.personalized','注意：':'ai.note','显示 AI 巡检助手（右侧聊天框）':'ai.show_assistant',
 # 安全自治
 '安全自治 DBA 闭环':'auto.title','审批闸门':'auto.gate','⚡ 触发自治闭环':'auto.trigger',
 '全局自治开关':'auto.global_switch','闭环详情':'auto.detail',
 # 计划（多个界面共用，"计划"）
 '计划':'dr.plan',
}
# 属性 -> 键 (形如 'placeholder:原文' / 'title:原文')
PROPS = {
 '如 mysql-daily':'dr.plan_name_ph','如 /path/to/backup':'dr.src_path_ph','如 *.tmp, cache/':'dr.exclude_ph',
 '如 0 2 * * *':'dr.cron_ph','选择或输入容器名':'bak.container','刷新容器列表':'bak.refresh_containers',
 'sk-...（OpenAI）或 your-key（DeepSeek 等）':'ai.key_ph',
}
RANGES = {'SQL审核':(10222,10335),'备份页':(10603,10692),'容灾备份':(10692,10805),
 'APIKey':(10856,10924),'AI配置':(10935,11050),'安全自治':(13515,13602)}

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed = 0
    for name,(a,b) in RANGES.items():
        n=0
        for i in range(a-1,min(b,len(lines))):
            ln=lines[i]
            # 文本节点：>中文<  精确
            for zh,key in CUSTOM.items():
                token='>'+zh+'<'
                if token in ln and 'data-i18n="'+key+'"' not in ln:
                    # 找到该文本所在开标签，插 data-i18n
                    idx=ln.index(token)
                    lt=ln.rfind('<',0,idx); gt=ln.find('>',lt)
                    tagseg=ln[lt:gt]
                    if 'data-i18n' in tagseg: continue
                    ln=ln[:gt]+' data-i18n="'+key+'"'+ln[gt:]
                    n+=1
            # placeholder/title 属性
            for zh,key in PROPS.items():
                for attr,dk in [('placeholder','data-i18n'),('title','data-i18n-title')]:
                    pat=attr+'="'+zh+'"'
                    if pat in ln and dk+'="'+key+'"' not in ln:
                        ln=ln.replace(pat, dk+'="'+key+'" '+pat,1)
                        n+=1
            if ln!=lines[i]:
                lines[i]=ln
        print(f'[{name}] wired {n}')
        changed+=n
    IDX.write_text('\n'.join(lines),encoding='utf-8',newline='')
    print(f'TOTAL {changed}')

if __name__=='__main__':
    main()
