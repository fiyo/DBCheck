# -*- coding: utf-8 -*-
"""精确接线：按 (行号, 中文原文, key, 类型) 给 HTML 元素补 data-i18n* 属性。
类型: text -> data-i18n; title -> data-i18n-title; ph -> data-i18n(INPUT占位)。
校验每行含目标原文且尚未接线；可重复运行（幂等）。
"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

WIRE = [
 (12562,'启动监控','monitor.btn_start','title'),
 (12564,'启动','monitor.btn_start_short','text'),
 (12566,'停止监控','monitor.btn_stop','title'),
 (12568,'停止','monitor.btn_stop_short','text'),
 (12570,'间隔','monitor.interval','text'),
 (12572,'秒','monitor.seconds','text'),
 (12575,'自动刷新 10s · 下次 -s','monitor.autorefresh_tpl','text'),
 (12579,'跨数据源 Top SQL 监控','monitor.slow_desc2','text'),
 (12619,'全部数据源','monitor.filter_all','text'),
 (12622,'最近 5 分钟','monitor.range_5m','text'),
 (12623,'最近 15 分钟','monitor.range_15m','text'),
 (12624,'最近 30 分钟','monitor.range_30m','text'),
 (12625,'最近 1 小时','monitor.range_1h','text'),
 (12628,'按耗时排序','monitor.sort_by_time','text'),
 (12629,'最大耗时','monitor.sort_max','text'),
 (12630,'总耗时','monitor.sort_total','text'),
 (12631,'执行次数','monitor.sort_count','text'),
 (12633,'搜索 SQL 关键字...','monitor.search_sql','ph'),
 (12634,'筛选','monitor.filter_btn','text'),
 (12635,'导出 CSV','monitor.export_csv','text'),
 (12643,'数据源','monitor.sql_col_src','text'),
 (12644,'执行耗时','monitor.exec_time','text'),
 (12645,'执行次数','monitor.sql_col_count','text'),
 (12646,'总耗时','monitor.sql_col_total','text'),
 (12647,'SCHEMA','monitor.sql_col_schema','text'),
 (12648,'用户','monitor.sql_col_user2','text'),
 (12649,'SQL 摘要','monitor.sql_col_text','text'),
 (12650,'严重度','monitor.sql_col_severity','text'),
 (12654,'当前未发现慢查询，系统运行良好','monitor.slow_empty','text'),
 (12666,'启动监控','monitor.btn_start','title'),
 (12668,'启动','monitor.btn_start_short','text'),
 (12670,'停止监控','monitor.btn_stop','title'),
 (12672,'停止','monitor.btn_stop_short','text'),
 (12674,'间隔','monitor.interval','text'),
 (12676,'秒','monitor.seconds','text'),
 (12679,'自动刷新 10s · 下次 -s','monitor.autorefresh_tpl','text'),
 (12683,'全数据源连接数 & 会话热力图','monitor.conn_desc2','text'),
 (12690,'总活跃连接','monitor.overview_total_conn','text'),
 (12698,'连接使用率最高','monitor.conn_highest','text'),
 (12709,'最长空闲连接','monitor.conn_longest_idle','text'),
 (12717,'阻塞会话','monitor.conn_blocked','text'),
 (12720,'系统运行正常，无阻塞','monitor.conn_no_block','text'),
 (12726,'全部数据源','monitor.filter_all','text'),
 (12728,'刷新','monitor.refresh','text'),
 (12736,'各数据源连接数（当前/最大）','monitor.conn_bars','text'),
 (12738,'暂无连接数据','monitor.conn_no_data','text'),
 (12743,'连接数热力图（最近 12 小时）','monitor.conn_heatmap_12h','text'),
 (12746,'数据采集中，请稍候...','monitor.heatmap_loading','text'),
 (12760,'当前活跃会话（TOP 10）','monitor.active_sessions_top','text'),
 (10375,'⟳ 重载配置','sched.reload_config','text'),
 (10375,'手工编辑过 scheduler_jobs.json 后，点击此处立即从文件重载任务配置','sched.reload_config_tip','title'),
 (14166,'支持 .html / .htm，最大 50MB','awr.file_hint','text'),
 (14186,'🤖 问一下 BIC-QA','awr.ask_bicqa','text'),
]

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed = 0; skipped = 0
    for lineno, zh, key, typ in WIRE:
        i = lineno - 1
        if i >= len(lines):
            print(f'WARN L{lineno} out of range'); skipped += 1; continue
        line = lines[i]
        if zh not in line:
            print(f'SKIP L{lineno} 原文未找到: {zh!r}'); skipped += 1; continue
        attr = {'text':'data-i18n','title':'data-i18n-title','ph':'data-i18n'}[typ]
        if attr + '="' + key + '"' in line:
            continue  # 已接好
        marker = 'data-page-node-id='
        if marker in line:
            new = line.replace(marker, attr + '="' + key + '" ' + marker, 1)
        else:
            pos = line.rfind('>')
            new = line[:pos] + ' ' + attr + '="' + key + '"' + line[pos:]
        lines[i] = new
        changed += 1
        print(f'OK L{lineno} [{typ}] {zh!r} -> {key}')
    IDX.write_text('\n'.join(lines), encoding='utf-8', newline='')
    print(f'Wired {changed} attributes, skipped {skipped}')

if __name__ == '__main__':
    main()