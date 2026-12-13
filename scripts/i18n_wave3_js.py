# -*- coding: utf-8 -*-
"""JS 拼接中文国际化：仅在指定行号区间内，把中文片段替换为
' + (i18n('key')||'原文') + ' 的拼接形式。限定行范围避免误伤其它页面。可重复运行。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

# (行号, 中文片段, key)  —— 行号按当前文件；脚本校验该行含原文
R = [
 (8018,'基础信息','ds.basic_info'),
 (8026,'连接信息','ds.conn_info'),
 (8020,'请选择数据库类型','ds.select_dbtype'),
 (8037,'使用 SID 连接（jdbc:oracle:thin:@host:port:SID，区别于默认的服务名格式）','ds.use_sid'),
 (8038,'（可选，留空则使用上方主机/端口/服务名）','ds.jdbc_url_hint'),
 (8039,'连接模式 (connection_mode)','ds.conn_mode'),
 (8039,'（SQL Server 双轨驱动路由）','ds.conn_mode_hint'),
 (8039,'jdbc（JPype1 + mssql-jdbc.jar，默认）','ds.mode_jdbc'),
 (8039,'odbc（pyodbc）','ds.mode_odbc'),
 (8039,'auto（优先 JDBC，失败回退 ODBC）','ds.mode_auto'),
 (8040,'JDBC 驱动版本','ds.driver_version'),
 (8040,'（驱动管理登记；留空=用激活版本）','ds.driver_version_hint'),
 (8040,'默认（激活版本）','ds.default_active'),
 (8041,'启用 TLS 加密 (encrypt)','ds.encrypt'),
 (8041,'关闭时兼容无证书内网环境；开启需服务器提供受信任证书','ds.encrypt_hint'),
 (8042,'信任服务器证书 (trustServerCertificate)','ds.trust_cert'),
 (8043,'MongoDB 连接参数','ds.mongo_params'),
 (8043,'连接模式','ds.connect_mode'),
 (8043,'认证源','ds.auth_source'),
 (8043,'认证机制','ds.auth_mech'),
 (8043,'副本集','ds.replica_set'),
 (8043,'SCRAM-SHA-256（留空默认）','ds.auth_mech_ph'),
 (8043,'留空表示单机','ds.standalone_hint'),
 (8043,'TLS CA 证书路径','ds.tls_ca'),
 (8043,'TLS 客户端证书路径','ds.tls_cert'),
 (8043,'留空不使用','ds.blank_unused'),
 (8043,'启用 TLS','ds.tls_enable'),
 (8043,'允许无效证书','ds.tls_invalid'),
 (8044,'集群种子节点','ds.seed_nodes'),
 (8044,'（多个用逗号分隔 host:port）','ds.seed_nodes_hint'),
 (8050,'🔐 启用 SSH 系统信息采集','ds.ssh_enable_full'),
 (8055,'🌉 通过 SSH 隧道连接数据库','ds.ssh_tunnel'),
 (8055,'（数据库流量经跳板机本地端口转发）','ds.ssh_tunnel_hint'),
 (8059,'SSH 主机地址','ds.ssh_host_label'),
 (8060,'与数据库主机相同','ds.ssh_host_ph'),
 (8061,'SSH 端口','ds.ssh_port_label'),
 (8063,'SSH 用户名','ds.ssh_user_label'),
 (8065,'认证方式','ds.auth_method'),
 (8067,'密码认证','ds.auth_password'),
 (8068,'私钥文件','ds.auth_key'),
 (8070,'SSH 密码','ds.ssh_password_label'),
 (8071,'SSH 登录密码','ds.ssh_password_ph'),
 (8074,'私钥文件路径','ds.ssh_key_path'),
 (8075,'C:\\Users\\xxx\\.ssh\\id_rsa','ds.ssh_key_path_ph'),
 (8076,'私钥文件密码','ds.ssh_key_pass'),
 (8077,'私钥文件的密码（如果私钥加密）','ds.ssh_key_pass_ph'),
 (8082,'💻 宿主采集通道（Windows 服务 CPU / 内存）','ds.host_channel'),
 (8084,'目标机系统','ds.target_os'),
 (8086,'自动识别（Linux 优先，失败转 Windows）','ds.os_auto'),
 (8090,'关心的服务名','ds.services'),
 (8091,'留空自动识别数据库服务；支持 * 通配、逗号分隔','ds.services_ph'),
 (8083,'Linux / Unix（Shell /proc）','ds.os_linux'),
 (8087,'Linux / Unix（Shell /proc）','ds.os_linux'),
 (8088,'Windows（PowerShell）','ds.os_windows'),
 (8093,'仅影响服务器信息采集，与数据库连接方式无关。Windows 没有按服务统计 CPU 的原生计数器，此处取服务对应进程的两帧 CPU 时间差分；svchost.exe 等共享宿主进程无法精确拆分，表格会标注「共享」。','ds.host_channel_hint'),
 (8101,'🔗 测试连接','ds.test_conn_full'),
]

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    done = set(); changed = 0; skip = 0
    for lineno, zh, key in R:
        i = lineno - 1
        if i >= len(lines):
            print(f'WARN L{lineno} OOR'); skip += 1; continue
        line = lines[i]
        if zh not in line:
            # 长片段可能在早先替换中被拆散，属正常（已处理）；记录但不报错
            skip += 1; continue
        marker = "i18n('" + key + "')"
        if marker in line:
            continue
        repl = "' + (i18n('" + key + "')||'" + zh + "') + '"
        lines[i] = line.replace(zh, repl, 1)
        changed += 1
        print(f'OK L{lineno} {zh[:26]!r} -> {key}')
    IDX.write_text('\n'.join(lines), encoding='utf-8', newline='')
    print(f'JS replaced {changed}, skipped {skip}')

if __name__ == '__main__':
    main()
