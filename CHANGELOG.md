# Changelog

## v27.1.2.0 (2027-01-02)

### 新增：数据库漏洞风险检测（社区版独立菜单）

- 新增 `modules/vulnerability/` 内核：紧凑离线情报包校验与 SQLite 存储（`cve.db`）、版本规范化与四策略匹配、四态结论（受影响 / 未受影响 / 无法确定 / 未覆盖）与置信度标记；独立扫描台账 `vuln.db`，只做只读版本与补丁比对，不做主动探测或利用验证。
- 新增独立前端页面「漏洞风险检测」与 `assets/web/static/{js,css}/vulnerability.*`：支持实时只读采集 / 巡检快照 / 手工核查三种指纹来源、按单个数据源检测、离线情报包导入与在线更新、风险明细分页筛选、CSV / Excel 导出（附归属声明）；侧栏「变更与安全」分组与九语言菜单文案同步。
- 新增 `scripts/build_vuln_feed.py`：从 NVD API 2.0 与 CISA KEV 构建 < 1 MB 紧凑标准整包（含 `manifest.json`、`NOTICE.txt`、sha256），支持 `--use-cache` 离线复现与 `--install-to` 直装；首批 1,767 条 CVE / 14,427 条区间规则覆盖 MySQL、MariaDB、PostgreSQL、SQL Server 等。
- 在线升级下载支持 Range 断点续传与失败重试，失败写入进度并清理 `.part`，修正升级失败提示文案。

### 修复与优化

- `deploy/requirements.txt` 为 `dmpython`、`gbase8sdb` 添加 macOS 平台标记，修复 macOS 依赖安装失败。
- 风险明细表固定列宽：收窄摘要列，资产、CVE / 公告、置信度列不折行；字段标题统一禁止中文按字折行。

> 归属声明：漏洞情报包含 NVD 数据，但未经 NVD 认可或认证；Oracle / DM8 的 NVD CPE 覆盖稀疏，「未受影响」不代表无漏洞。

## v26.12.24.0 (2026-12-24)

### 新增：StarRocks 兼容与数据库版本全链路补采

- 内置 StarRocks 类型（FE MySQL 协议端口 9030，默认库留空不误填 mysql），测试连接、原生连接与大屏采集统一适配；进程列表改用 SHOW PROCESSLIST，并补充 2003 连接超时诊断提示。
- 大屏弹窗与详情概览补数据库版本：8 类家族按各自版本 SQL 采集，一次采到即按「实例 + 类型 + 地址」缓存；版本 SQL 纳入 JDBC 批量白名单，oracle_jdbc / sqlserver_jdbc / pg / db2 / gbase 等均不再 N/A，隔离类型 uxdb_jdbc 保持独立模板不变。

### 修复：数字孪生详情面板串实例与表空间余量口径

- 将 numOrNull 提升为全局函数，修复无 free_pct 的实例（MySQL / SQLServer / HaloDB 等）在「已用最大(MB)」回落分支抛 ReferenceError、详情面板停留在上一次实例的问题。
- SQL Server 仅当文件组全部文件都设 max_size 上限时计算剩余可扩展 MB / 百分比；无上限时前端回落显示「已用最大(MB)」，全空 free_mb / free_pct 列隐藏，不硬造百分比；九语言补充对应文案。

## v26.12.23.0 (2026-12-23)

### 修复：MySQL 连接错误累积触发 1129 封禁

- 统一采集路径移除每 15s 一次的裸 TCP 半握手探测，可用性由真实数据库建连决定，真实建连耗时覆盖 latency_ms（标注 db_connect / tunnel_connect）。
- 连接层渐进退避：连续失败 5 次起按 60s → 120s → 240s → 300s 降频，退避期不发起任何数据库握手、仍落宿主快照；仅在采集可用时清零失败计数。

### 优化：MySQL 系全链路统一 pymysql 与菜单调整

- mysql / mariadb / tidb / oceanbase 的测试连接（regular/pro）、离线巡检、15s 实时监控与大屏全部统一 pymysql，移除 JDBC 子进程与 driver_version 分支，前端隐藏对应「JDBC 驱动版本」下拉，消除测试连接与监控驱动口径分裂。
- 隐藏「订阅与绑定」侧边栏菜单入口（页面与后端 API 保留，便于后续功能开放）。

## v26.12.22.1 (2026-12-22)

### 优化：数据源连接身份直观展示

- 首页实时监控数据源下拉显示「名称 (IP:端口 · 类型)」，同名数据源可直接按地址区分；`/api/pro/metrics/summary` 与 datasources 回退分支同步补 `host`/`port`。
- 数字孪生标签悬浮提示补 IP:端口，可见标签保持简短，避免拉宽标签导致碰撞与建筑避让淘汰率上升。
- 大屏详情弹窗头部显示 `host:port`、Oracle `SERVICE=`/`SID=`、`SYSDBA` 与自定义 JDBC URL 标记，便于排查「大屏表空间与客户端查询不一致」时快速确认连的是哪个库/容器；大屏快照与节点透传连接身份字段（不含凭据）。
- 修正官网版本同步脚本 `scripts/sync_site_version.py` 指向 `raccoonx/index.html`，下个发版周期可一条命令同步官网。

## v26.12.22.0 (2026-12-22)

### 修复：Oracle 深采与实时监控诊断

- Oracle 深采批量子进程统一 `jpype` 建连模式并包装 `JdbcConnectionWrapper`，与数据源测试连接同口径，解决 Windows Server 2019 + Oracle 12c「测试连接正常、首页实时监控深采失败 `SQLRecoverableException`」；SYSDBA 属性与服务名默认口径保持一致。
- 连通性诊断报错截断由 56 字符放宽至 260 字符并支持悬浮全文，避免 ORA 错误码恰好被截掉；宿主采集失败原因区分「已填 SSH 未启用开关」与「未配 SSH」。
- 深采子进程登记全局进程表，超时与中止按进程树清理，杜绝 Windows 上残留 JVM 孤儿进程占用数据库会话。

### 优化：数字孪生、远程终端与 Relay

- 数字孪生园区异常告警灯与工人状态、树木健康度、柔和浅棕配色、标签避让与绿化密度调整；历史回放隔离维护态与实时拓扑边，画布整体上移并支持 Ctrl+拖动平移。
- 远程终端修复输入链路与脚本管理死链，深色主题标签文字对比度修复。
- Relay 上报脱敏监控快照并新增节点快照查询接口，支撑手机端能力集 gate；九语言提示补充平移操作说明。
- README 与发版说明统一 Docker compose 启动方式并内嵌纯镜像版 compose，供无源码用户下载使用。

## v26.12.20.0 (2026-12-20)

### 新增：在线升级国内源与 Docker 自动升级（#69）

- 版本检测改为国内官网 manifest 优先、GitHub Releases 备用，下载包按（操作系统 + CPU 架构）精确匹配 Windows / Linux / macOS 的 x86_64、aarch64、arm64 客户端，SHA256 强制校验。
- Docker 容器新增 sidecar 自动升级：Web 容器不挂 docker.sock，仅经共享卷投递命令；sidecar 拉新镜像、校验版本、备份数据卷、复用原容器配置重建，全程不删卷，失败自动回滚；Web 页面提供「自动升级」按钮与进度轮询。
- 陈旧升级进度超过 30 分钟自动判定失败，修复 Docker 重拉镜像后仍永久显示「升级中」；Docker 环境隐藏本地升级按钮并禁止直接调用，升级指引补齐三个具名卷、升级前备份与禁 `down -v` 等数据杀手提醒。
- 官网下载链接切换国内路径，发行包与常见压缩包格式加入 .gitignore，避免大包误入 GitHub 备用站。
- 统一 Docker 启动说明：README 与发版说明改为 `cd deploy && docker compose pull && docker compose up -d`（唯一支持在线自动升级的方式），镜像 tag 一律带 `v` 前缀（不带 v 的 tag 不存在）；达梦 DM8 的 `LD_LIBRARY_PATH` 已由镜像 entrypoint 内置，无需手动传 `-e`。发版说明由 `gen_release_append.py` 自动生成，今后打 tag 自动套用该规范。

### 优化：数字孪生组合造型、主题系统与连接测试诊断（#69）

- 数据库实例建筑由 9 种单体几何扩到 15 种，新增主楼+侧翼、双机柜、圆柱附房、四坡顶、卫星小仓等简单物体拼接造型，侧翼随 QPS 高度动画同步缩放；画布支持 Ctrl/Cmd+鼠标拖动平移。
- 主题系统去重并新增亮色主题、深浅分组、三页统一下拉浮层；数字孪生换肤强制重建地块纹理，园区地面/道路配色与透明度随主题适配，围墙改为篱笆样式。
- 连接测试子进程崩溃（如 Windows 退出码 3221225477）给出可读原因与处理建议，不再只显示退出码。

## v26.12.19.0 (2026-12-19)

### 优化：数字孪生园区真实拓扑与视觉交互（#69）

- 楼间连线改用真实拓扑身份（Oracle ADG / RAC 自动边 + twin_links 手动边），移除按“同类型 + 同环境”推断的无意义关联牌。
- 移除「N 个实例标签未展示」提示牌；新增程序化针叶 / 阔叶树、灌木、路灯与长椅装饰，默认开启，园区更接近真实场景。
- 建筑高度指标（QPS / TPS / 当前连接数）改为 P95 基准 + log1p 压缩并封顶，降低低负载实例虚高，避免单点尖峰带偏全局尺度。
- 深色主题灯杆提亮并加低强度自发光；修复多标签悬停时信息框反复闪动；九语言国际化文案同步清理。

## v26.12.18.0 (2026-12-18)

### 新增：数字孪生园区增强（#105 / #69）

- 合入 PR #105：大屏企业 Logo 可配置、数字孪生控制与品牌显示、楼体状态可视化、园区取景与聚合标签优化（社区贡献者 yangyunlong8866）。
- 自动巡航、楼底容量环（连接 / CPU / 内存三色弧）、中央 KPI 态势条、展示模式与折叠实例可见性牌；异常楼关联连线与色盲友好带色字形图例，宕机楼不再下沉。
- 数据核心换四层套叠立体晶体与轨道 / 脉冲完整动画；顶部工具区改纵向流式容器并按园区宽度自适应，修复窄窗口与低分辨率下按钮叠加。
- 九语言国际化文案与注入键同步补齐。

### 修复：OceanBase MySQL 租户性能曲线（#69）

- 修复 OceanBase MySQL 租户性能曲线采样为空与响应延迟恒为零的问题。

## v26.12.17.0 (2026-12-17)

### 新增：平台内配置反向代理子路径

- 在线更新页的部署指引新增「反向代理子路径部署」卡片：填入前缀即保存、即时生效，不用记忆环境变量、不用重启；平台内直接给出与当前前缀匹配的完整 Nginx 配置示例，可一键复制，九语言文案同步。
- 前缀按 `X-Forwarded-Prefix` 请求头匹配生效，直连后端端口仍按根路径工作，Nginx 未配好时不会把整站锁死；`DBCHECK_CONTEXT_PATH` 等环境变量降级为可选覆盖，`DBCHECK_CONTEXT_PATH=/` 可作误配后的逃生通道。
- 中英文 README 与 `docs/nginx/raccoonx-subpath.conf` 注释同步为「平台配置为主、环境变量可选覆盖」。

### 修复：定时巡检会话空挂占满（#104）

- 巡检连接生命周期统一收拢到 `BaseInspectionEngine`：幂等连接、会话登记与会话作用域、游标 / 模板库 / SSH 隧道的 try-finally 释放，覆盖全部 25 种巡检器与 28 个 getData 入口；此前 `collect_data` 重复建连会让每轮至少多留一条库端会话。
- 手动巡检、定时巡检、插件巡检、连接测试与配置基线 / 索引健康专项任务在成功、异常、中止路径都会关闭目标库连接；插件巡检子进程的 stdout 读循环增加硬 deadline，超时杀进程树，避免按 cron 周期累积空挂会话。
- MySQL 协议系 JDBC URL 自动补 `connectTimeout` / `socketTimeout`，`DriverManager` 设 15 秒登录超时；Oracle 裸连接与 SSH 隧道、SQL Server 驱动重试、Redis / Redis Cluster / MongoDB 连接测试、三个本地 SQLite store 的连接关闭一并补齐。

## v26.12.16.0 (2026-12-16)

### 新增：企业级导航菜单架构（#103）

- 左侧导航按数据库运维场景重整为 10 个一级分类，49 个原有功能入口与业务路由全部保留。
- 支持一级分类独立展开折叠、菜单快速搜索（含空状态提示）、自动展开当前页面所属分类、显示偏好持久化与一键恢复默认布局；九语言文案同步。
- 复用已有品牌区折叠与 Logo 最小化能力，兼容现有主题、国际化与 RBAC 权限过滤；`.gitignore` 补充忽略 Playwright 会话产物。

### 改进：仪表盘显示偏好与告警环境筛选（#102）

- 监控大屏新增显示设置：原始品牌 / 通用标题 / 自定义标题 / 隐藏标题四种模式，版本号独立显隐，配置存本机浏览器。
- 告警策略环境筛选改为显式全选，空选择前端与后端双重拦截；旧版 `groups: []` 读取时预转全选，升级后不漏发告警、不丢已存策略。
- 侧栏品牌区支持独立折叠，状态持久化。

## v26.12.15.0 (2026-12-15)

### 新增：报告配置与告警通知策略（#98 / #99 / #100）

- PR #98：报告三种导出模式（标准报告 / 企业定制 / 原始品牌）品牌开关严格隔离，切换时重置状态；修正导出语义矛盾与 PDF 弹窗被拦截的问题，原始品牌模式强制保留平台署名与 Apache-2.0 最小署名。
- PR #99：报告模板配置页支持按报告类型分别选择模板，SLA 可用性报告、巡检报告等产物各用各的配置，预览与导出同源。
- PR #100：新增可配置的告警分级与通知策略，按告警级别、事件类型决定通知与否及渠道；状态机保证「触发—升级—恢复」有序流转，避免未告警误发恢复。

### 新增：慢查询监控覆盖率（#101）

- 慢查询页新增覆盖面板，将「数据源 × 采集状态」统一为七态分类，分母口径全站一致；单源失败隔离，不影响整批采集。

### 改进：通知配置、账户安全与作者手记

- 告警通知配置页重构为标签布局，渠道分标签、概览独立、报告基址置后，邮箱输入框纳入统一表单样式；九语言补齐，保存与测试操作加管理员权限校验。
- 侧栏及头像菜单的「账户与安全」入口改为右侧打开内嵌页面，不再弹中心大模态框。
- 作者手记「一封感谢信」与「我的故事」合并为信笺式长文，文案重新组织；支持者名字云改从官网名单拉取，30 分钟同步，断网回退随包快照。
- 公告与捐赠名单拉取改为多域名静默 fallback，任何失败零输出、沿用本地缓存，不再污染巡检日志。
- relay-agent 日志改走独立日志通道；裸 IP 自签证书端点放宽校验，域名保持严格，可用环境变量强制恢复严格模式。
- 捐赠名单新增支持者 *维（18→19 人），官网与本地快照同步。

### 修复：监控采集跨库 SQL 误投（#96）

- 深采 SQL 按数据库族隔离，确定性不兼容 SQL 增加带条件的能力缓存（连续两轮确认、配置指纹自愈、30 分钟放行重试），避免周期性刷日志。

## v26.12.14.1 (2026-12-14)

### 新增：一键在线升级（#69）

- 新增「系统管理 → 在线更新」页：检测新版本、Release 渠道切换、下载发行包、离线包上传、升级历史与部署指引，九语言全量文案。
- 升级链路：强制 SHA256 校验（GitHub asset 无 digest / 离线包无 .sha256 一律拒绝）、升级前一致性备份（失败即中止）、解压路径穿越防护、健康检查校验真实版本号、失败按 manifest 精确回滚程序文件。
- 数据红线：发行包携带 `data/` 成员或落入真实 DATA_DIR 即拒绝解压；程序交换/回滚全程不触碰用户数据目录；`data/` 改为整目录忽略，运行时数据零入库。
- 进度全程可见：校验/下载/备份/解压/替换/启动/健康检查八阶段提示，下载显示真实字节百分比；服务重启窗口显示「升级进行中，请稍候」，页面重入自动恢复轮询。

### 修复：升级前备份失败被静默放行（#69）

- 备份结果判定从 `ok` 改为读 `success`/`errors`，失败即抛错中止，不再派生 worker；fail closed 覆盖空结果与异常结构。

## v26.12.14.0 (2026-12-14)

### 新增：手机端订阅绑定与官方/自建中继选择（#69）

- 新增订阅绑定页：节点身份、订阅开关、一次性配对码、恢复码与身份备份；订阅开启即向云中继注册节点，未认领节点在管理总览同样可见。
- 中继服务改为「官方中继 / 自建中继」二选一：官方地址由 `modules/config/relay.py` 统一读取，不下发浏览器、界面不展示；自建选项可填写地址，当前仅支持官方中继（`SELF_RELAY_ENABLED` 开关一行开放）。
- 订阅绑定页布局改为概览条 + 双栏卡片，开关复用 toggle 组件，九语言补齐 13 个界面文案，侧栏菜单标注「开发中」。
- 按技术方案补充中继说明：中继只协助配对与长连接建立，不存数据库凭据、原始报告与 SQL 明文，原文按需从本地节点拉取。

### 修复：监控采集按数据库族隔离与 SQL 负缓存（#96）

- 按 family 隔离首页深采 SQL、修 PG 慢查 `ROUND` cast 错误、新增确定性不兼容 SQL 负缓存；`uxdb_jdbc` 模板键隔离并剔除 Oracle 3 条历史候选 SQL。PG 每轮批量 SQL 20 → 10，`uxdb_jdbc` 15 → 1。

## v26.12.13.1 (2026-12-13)

### 改进：界面预览与使用体验

- 中英文 README 新增「界面预览 / Screenshots」章节，展示首页实时监控与监控大屏数字孪生园区两张截图。
- 数据源管理列表精致化：紧凑单行布局、按分组着色竖条、监控状态与生命周期状态徽标，全部数据库类型统一圆角矩形标签背景，深色主题蓝色文字对比度修复。
- 全页面九语言翻译补齐；语言切换下拉固定显示各语言母语名；用户头像下拉「系统管理」改名「账户与安全」；实时监控实例下拉按数据源分组（生产 / 测试 / 开发）；作者手记二维码移除 PC 端扫码指引、平台标签补充 Linux。

## v26.12.13.0 (2026-12-13)

### 新增：数据源生命周期管理与 SLA 停用扣减（#94）

- 数据源新增启用/停用生命周期：停用区间落库审计，计划停用时长从 SLA 可用性与报告指标中按区间并集扣减；历史故障事件保留。
- 监控大屏与可用性报告同步展示停用状态，新增停用数据源筛选与启停操作入口；九语言补齐生命周期相关文案。

### 改进：数字孪生状态可视化与官网内容拉取

- 数字孪生园区建筑顶球改为按实例状态着色（正常绿/预警橙/严重红/宕机灰）并恢复高亮，外墙与楼冠同源显示状态；数据库类型识别交由园区地面色、楼顶色带与贴地铭牌承担。
- 顶部公告与作者手记捐赠名单改从固定 IP 端点拉取；裸 IP 自签证书仅对两个官方白名单 URL 放宽校验，其它地址保持默认严格校验。
- 版本号升级至 v26.12.13.0，中英文 README 版本徽标同步。

## v26.12.12.0 (2026-12-12)

### 新增：计划维护模式与 SLA 排除（#83）

- 维护窗口与维护记录持久化，采集与告警在维护期协同避让；计划维护时长从 SLA 可用性指标与可用性报告中排除。
- 数据源维护状态控制与多语言界面（#90），九语言补齐维护相关文案。

### 新增：报告模板配置与自定义品牌（#90）

- 新增报告模板配置页：企业 Logo / 名称 / 部门 / 标题 / 副标题 / 宣传语 / 编号 / 密级 / 编制与审核 / 自定义页眉页脚、A4 方向、主色调与 9 项品牌显示开关；POST 草稿实时预览不落盘。
- 三种模板模式预设（标准报告 / 企业定制 / 原始品牌），原始品牌强制保留 RaccoonX 品牌与 Apache-2.0 最小署名。
- SVG 上传加固（拒绝外部引用与 import）、读配置失败不写回；所有报告模式保留平台归属与署名（2c692d4）。

### 改进：账户安全与密码策略

- 管理页新增「安全策略」标签，12 项策略参数可配置并落库；强制改密页 `{n}` 占位符改为真实最小长度；未登录访问强制改密页自动回登录页。
- 登录守卫、密码重置与历史库兼容加固。

### 改进：菜单收敛与交互

- 侧栏「用户及权限管理」改名「系统设置」，新增「告警通知配置」「巡检模板配置」；删除「巡检配置」分组与重复入口，基线 / 告警 / 巡检项 / 阈值 / 服务器阈值统一为合并标签页。
- 删除用户 / 角色的 `alert/confirm` 改为页面内 div 确认弹窗。

### 改进：报告模板配置九语言翻译补齐

- 新增 / 补译 93 个键（27 个中文占位补译 + 66 个新键），另补 5 个菜单 / 按钮 / 标题键；九语言键集合首次完全一致（繁中缺键 61→0）。
- placeholder、A4 方向、模式卡片、品牌开关、Logo 文案与 21 条交互提示全部接入 i18n，语言切换时动态区域重渲染并保留勾选态。
- 预览示例数据按语言取分组名、实例名与统计范围；补齐报告五章节标题、环境汇总表头与品牌字段标签共 14 个 `sla.html.*` 键，消除预览正文的中文回退。
- 企业名称输入框提示去实名；HTML 导出文件名、平台 Logo 与版本号「双 v」修正。

### 其它

- 捐赠名单新增支持者 *维（18→19 人），作者手记离线快照与官网文字云同步。
- 版本号升级至 v26.12.12.0，中英文 README 版本徽标同步。

## v26.12.11.1 (2026-12-11)

### 改进：启动 Banner 品牌统一为 RaccoonX

- 新增 `modules/core/banner.py` 作为唯一出口：图形精简为 `RX` 两字母（6 行 / 19 列，原 DBCHECK 约 60 列），完整品牌名由版本行承载；窄终端（<48 列）或非 TTY 输出自动省略图案，避免 ANSI 转义污染管道 / CI 日志。
- CLI、Web 启动横幅与 6 个 skill 脚本共 10 处入口统一改用 `banner_art()`，软件名改从 `brand.PRODUCT_NAME_EN` 读取；另修正 6 处 `--help` 描述中的产品名为 RaccoonX。
- 保留版权头、仓库地址与 `DBCheck-Pro-XXXX` 许可证占位符，内部包名 / 命令 / 路径不变。

### 改进：登录页视觉重设计

- 移除吉祥物与徽章，改用放大 logo 作为主视觉（110px 图标 + 玻璃底板 + 呼吸光晕），品牌名与 slogan 重排。
- 四个特色由纵向列表改为 2×2 玻璃卡片，带渐变细线与序号，hover 上浮高亮；raccoon / dawn 及六套 `--p-*` 主题配色全部覆盖，小屏自适应。

### 其它

- 更新品牌 logo 图片资源，修正中英文 README 的 logo 引用路径，补充打赏记录。

## v26.12.11.0 (2026-12-11)

### 新增：反向代理子路径部署支持（context path）

- 后端统一解析部署前缀：`DBCHECK_CONTEXT_PATH` > Flask `APPLICATION_ROOT` > WSGI `SCRIPT_NAME`；`X-Forwarded-Prefix` 仅在 `DBCHECK_TRUST_XFP=1` 时信任，避免伪造前缀造成跳转越权。固定前缀下自动设置 `SESSION_COOKIE_PATH`。
- 新增 `assets/web/static/js/ctx_boot.js` 前端引导补丁，统一为 `fetch`、`EventSource`、`XMLHttpRequest.open`、`window.open`、Socket.IO `io()` 及动态注入的 DOM 资源地址补前缀；直连部署（无前缀）零开销、零回归。
- 登录跳转与模板内联跳转统一经 `ctx_url()` 生成，避免子路径部署下跳转到根路径后 404。
- 新增 `docs/nginx/raccoonx-subpath.conf` 示例：`/raccoonx` 无斜杠重定向、`proxy_pass` 尾斜杠剥前缀、Socket.IO Upgrade location。

### 文档：中英文 README 更新

- 版本徽标统一指向最新 Release，功能一览补充监控大屏三档画布（矩阵 / 拓扑 / 数字孪生）与数字孪生 3D 园区介绍。
- 新增「监控大屏与数字孪生」「反向代理与子路径部署」两节，中英文内容同步，并链接到完整 Nginx 示例配置。

## v26.12.10.0 (2026-12-10)

### 新增：监控大屏「数字孪生」3D 园区视图

- 大屏第三档画布「数字孪生」，内置本地 Three.js r128 离线包（MIT），首次进入按需加载，无外部网络依赖。
- 按数据源类型划分 33 个独立园区（覆盖 31 种数据库类型 + Redis / Redis Cluster），建筑形态随库型区分；正交路网、贴地园区铭牌、沿墙绿化与 RaccoonX 数据核心；无实例的园区给默认大小地面与预留基座，活跃园区向核心附近集中。
- 数据源标签改为屏幕空间小立牌，按真实 DOM 矩形做碰撞避让与密度控制，不再遮挡建筑；悬停信息卡展示类型、名称、IP、端口、状态、QPS、活动连接、表空间与 QPS 趋势线。
- 园区、文字、铭牌、路网配色跟随大屏十套主题，浅色主题自动切深色文字；贴地铭牌抬升并关闭 mipmap，解决远景文字被地面深度测试吃掉、笔画发虚导致看不清的问题。
- 记住上次选择的画布面板（矩阵 / 拓扑 / 数字孪生），默认视角放大至全景基准的 0.8 倍，fitRadius 基准不变，滚轮仍可拉远看全景。
- 九语言文案统一为「数字孪生 / Digital Twin」等，内部键名保持不变。

### 改进：监控大屏侧栏收缩与实例矩阵自适应（#91）

- 同侧两个辅助面板全部折叠时，该侧栏横向收缩为 46px 图标栏（仅保留功能图标与展开入口），中间实例矩阵自动向对应方向扩展；左右全部收缩时矩阵最大化利用可用宽度。
- 中间矩阵按实测可用宽度动态计算列数与每屏容量，优先增加同屏实例数而非拉伸卡片；grid 过渡期间对整页重建做 120ms 防抖，340ms 后按最终尺寸补绘图表。
- rail 模式下点击面板标题即可展开，折叠状态持久化；兼容多主题与多语言，不改动采集、告警及 SLA 统计逻辑。
- 适配数字孪生：侧栏过渡结束后同步重绘 3D 画布，避免画布停在中间宽度。

### 修复：MySQL 慢查询耗时单位与时间范围筛选（#89）

- `performance_schema` 的 `*_TIMER_WAIT` 是皮秒，原先除以 1e9（换算为毫秒）后直接当秒使用，耗时被放大 1000 倍；改为除以 1e12 得秒。
- 时间范围筛选改为按窗口起点前的基线帧与最新帧求计数器增量，并处理计数器归零场景，筛选窗口真实生效。

## v26.12.8.1 (2026-12-08)

### 改进：监控大屏辅助面板可独立缩小（#84）

- 大屏辅助面板新增独立折叠/展开控制，布局重算与图表 resize 同步处理，不影响主指标卡布局。

### 新增：数据源数量与分组统计（#86）

- 数据源页总数徽标改为「共 N 个数据源」，基于完整可见集合统计，不受当前分组筛选与搜索影响。
- 全部及各分组筛选芯片显示对应数量；数据中出现但未在分组定义里的分组也会兜底渲染，保证各芯片数量之和等于总数。
- 在线率报表中文菜单与标题统一为「SLA在线率报表」，九语言文案齐备。

### 新增：数据源 IP/标签快速搜索（#88）

- 数据源页新增客户端搜索框，支持实例名、IP、IP:端口、数据库名、服务名、标签与描述的模糊匹配，不区分大小写，同一 IP 多实例全部命中。
- 搜索在本地缓存上实时过滤，不发额外请求；切换分组或刷新列表时关键词保留，命中数量由摘要条显示，清空一键恢复。

### 新增：SLA 独立 HTML 可视化报告（#85）

- 新增单文件 HTML 报告与服务端 `/report/sla` 报告页，与 Excel/CSV 导出共用同一次 SLA 数据结果，保留分组、时间范围与实例过滤条件。
- PDF 导出默认改为打开服务端报告页并自动唤起打印（A4 横向、跨页重复表头、图表逐行分页），弹窗被拦截时自动退回原有页面内打印兜底。
- 报告路由复用 `_sla_visible_instances()` 数据隔离，按当前用户可见实例生成报告。

### 改进：监控账号权限指南完善（#87）

- 补充各数据库监控账号所需权限说明与 CDB/PDB 等变体示例，覆盖 Oracle、MySQL、PostgreSQL 等常见库型。
- 权限指南文案同步九语言，避免按旧指南授予不足或过度权限。

## v26.12.8.0 (2026-12-08)

### 修复：JDBC 采集子进程中文输出乱码（#69）

- `jdbc_collect_cli` / `jdbc_metrics_cli` 的结构化结果改为 `ensure_ascii=True` + UTF-8 字节直写 stdout，绕开 Windows 冻结版不尊重 `PYTHONIOENCODING`、按 locale(GBK) 落盘导致的中文乱码。
- 覆盖告警采集「连接失败」等中文错误、大屏 JVM 指标与首页深采结果；父进程无需改动，仍按 UTF-8 解析。
- 历史日志因读取时 `errors='replace'` 已丢失原始字节，无法事后还原；本次修复后续采集。

## v26.12.5.1 (2026-12-05)

### 改进：侧栏菜单按业务域重排（#80）

- 侧栏重组为 9 个分组：数据源管理、监控运维、智能巡检、巡检配置、部署与备份、变更与安全、AI配置与知识库、自动化工作流、系统管理；首页独立置顶。
- 菜单归属同步调整：远程终端归入变更与安全，信创合规归入变更与安全，巡检历史与 AWR 报告分析归入智能巡检，巡检配置管理与智能基线归入巡检配置，通知管理/API KEY管理/分享管理/作者手记归入系统管理。
- 取消原「巡检报告」「系统配置」分组标题，所有菜单功能与入口一个不少，合并组二级 Tab 与隐藏项保持原归属。
- 菜单 `id` 全部保持不变，URL 直达、`showPage()` 标题映射与 RBAC 过滤逻辑不受影响。

### 新增：用户及权限管理侧栏入口

- 系统管理分组新增「用户及权限管理」入口，与右上角头像下拉入口并存。
- `um_menu` 新增 `user-management` 菜单码，管理员角色自动授权，其它角色可按需单独授权。

### 改进：贡献者名单与作者手记致谢

- PR #81 作者 `yangyunlong8866-dotcom` 由 issue 贡献者调整到代码/PR 贡献者，计数同步更新（代码 4 / issue 39）。
- 「一封感谢信」新增一段致谢 PR 与 issue 反馈者，与下方贡献者徽章墙呼应；九语言文案齐备。

## v26.12.5.0 (2026-12-05)

### 修复：SQL 编辑器点击 oracle_jdbc 节点导致全站卡死（P0）

- 上一版在 Web 主进程直接启动 Oracle JDBC/JVM，JPype 原生线程会钉死 gevent hub；现改为统一的 `jdbc_editor_cli` 隔离子进程，stdin JSON 传参与密码，30 秒硬超时并杀进程树。
- SQL 编辑器的数据源/对象列表、只读执行、写执行四个 API 全部改走子进程桥接；保留 DB-API 游标适配与 SQL 审计日志路径。
- 冻结版 exe 在单实例守卫前注册 `--jdbc-editor-cli`；主进程连接入口加显式保护，防止再次误用导致冻结。

### 改进：SLA 在线率报表导出 PDF

- 导出不再直接打印主页面，改为生成 277mm 定宽、素白浅色的独立打印页，彻底避开主页面 flex/grid、ResizeObserver 与 ECharts 位图宽度导致的右侧裁切。
- 图表以 PNG 快照形式嵌入，等比铺满卡片；过滤按钮、分组、最近 7/30/90 天、KPI、实例明细与宕机记录全部保留。
- 弹窗被拦截时降级到旧打印路径并明确提示；九语言补齐导出按钮文案。

### 修复：Oracle/DM 表空间使用率可超过 100%

- 表空间 SQL 改为 CTE 先聚合数据文件、再关联表空间，消除一对多 join 造成的 `free_mb` 重复累加，避免大屏与 AI 诊断出现超过 100% 的异常值。

### 改进：监控大屏顶栏紧凑化

- 顶栏高度由 56px 收敛到 50px，按钮与标题间距重排，低分辨率下不再挤压标题或换行。

### 新增：监控账号最小权限授权指南（#81）

- 在数据源弹窗新增入口，提供 MySQL / PostgreSQL / Oracle / SQL Server / MariaDB 五类数据库的只读监控账号授权 SQL 与操作说明。
- 采用静态白名单 SQL，不含真实凭据；九语言文案齐备。

## v26.12.3.0 (2026-12-03)

### 新增：实例状态矩阵支持横向分页轮播（#77）

- 每屏容量按容器实测尺寸动态计算（列数 × 行数），适配不同分辨率与实例规模，不再写死条数。
- 支持圆点与左右箭头手动翻屏、左右平滑滑动；可选自动轮播（每 8 秒一屏，末尾回到第一屏），鼠标悬停、打开详情、页面隐藏或切到拓扑视图时自动暂停。
- 15 秒数据刷新重建 DOM 后保持当前页，不闪回第一屏。

### 改进：在线率报表图表自适应高度与排序（#76）

- 各实例在线率图表按实例数自适应高度（每行 26px），外层容器独立纵向滚动，避免名称截断、柱状图过密与数值重叠。
- 实例名标签宽度随容器自适应、柱宽上限 16px；悬停展示完整名称、分组、在线率、有效监控、不可用时长、监控异常与宕机次数。
- 新增「低 → 高 / 高 → 低」排序按钮，默认异常实例置顶；九语言文案齐备。

## v26.12.2.0 (2026-12-02)

### 改进：在线率报表分组筛选改为胶囊选项按钮

- 分组过滤由下拉框改为一组胶囊选项按钮（全部 / 生产 / 测试 / 开发），带环境色圆点与选中态，放在虚线描边的圆角容器中，与前面实心蓝色方形的时间范围按钮明显区分。
- 选项仍从 `/api/pro/groups` 全量拉取，不再依赖当前筛选结果，切换环境后仍可自由切回；窄屏自动换行。
- 选中值保存在隐藏域，时间范围、KPI 卡、实例表、宕机记录、Excel / CSV 导出以及大屏跳转链接沿用同一取值口径。

### 新增：在线率报表与监控大屏按环境分组联动（#74）

- 报表分组选项改为从全量分组接口填充，避免选中「生产」后其它分组选项消失；整体在线率、受监控实例、累计宕机次数、累计不可用时长与导出数据均按当前分组过滤。
- 监控大屏「整体 SLA（30 天）」卡按当前分组统计，切换分组立即刷新；点击卡片跳转报表时带上 `group=<code>`，报表首次进入自动应用该分组，之后手动切换不被 URL 覆盖。
- 后端分组过滤兼容老书签中的中文分组名与 `default`。

### 改进：数据源环境分组固定三套并支持多语言显示（#73）

- 添加数据源时分组只保留「生产 / 测试 / 开发」，不再保留 `default`，也不再允许自由新建或删除分组。
- 历史数据映射：`production → 生产`、`test → 测试`、`default → 开发`，未知分组统一收敛到「开发」；加载时执行并持久化回库。
- 分组内部值统一为英文 code（`production` / `test` / `development`），显示层通过九语言 i18n 翻译；同时兼容 #73 期间写入的中文历史值并反向迁回英文 code。
- 显示层覆盖数据源下拉、分组标签、SLA 筛选与表格、数字孪生分组表头、监控大屏分组按钮与详情。

### 修复：登录页移除演示账户提示（#70）

- 删除登录页明文展示的 admin / viewer / operator 演示账户信息块及全部主题样式。

### 修复：Oracle AI 诊断模板模式下指标恒为空

- 模板模式会跳过硬编码的「表空间」检查，AI 仍从空结果取数，导致误报「表空间数量为 0 / 监控账号缺权限」；现改为优先从模板章节读取真实表空间使用率，并新增「表空间使用率 Top5」指标。
- 同类缺口补齐等待事件与 Top SQL 的模板取数，兼容 11g / 19c 不同列结构、厘秒与微秒单位换算。
- `extract_risks_from_unified()` 补 `percent` 列名识别，修复 `USED PERCENT` 高风险未被识别的问题。

## v26.12.1.0 (2026-12-01)

### 新增：在线率报表（SLA）与可用性统计（#69）

- 新增 SLA 状态存储与聚合模块、三类 dashboard API（含数据源可见性隔离），支持按时间范围与分组统计实例在线率、宕机次数与不可用时长，并可导出 Excel / CSV。
- 新增独立「在线率报表」页面、监控大屏「整体 SLA（30 天）」汇总卡，九语言文案齐备。

### 改进：报表页紧凑化与大屏汇总卡按钮化（#69）

- 页头压缩为单行（标题 / 说明 / 日期范围），时间范围、分组、刷新与导出控件收进一条工具栏；修正全局 `select{width:100%}` 令分组下拉撑满整行、工具栏被挤成多行的问题。
- 4 张 KPI 卡改为「标题 + 数值同行、副标题一行」的两行紧凑布局，样式以 `#sla-kpi-grid` 限定作用域，不影响首页与其它监控页。
- 大屏 SLA 汇总卡改为实心主题色行动按钮，带箭头与「查看报表」CTA，新增 `sla.screen_cta` 九语言键。

## v26.11.26.1 (2026-11-26)

### 改进：首页成就徽章升级为 16 枚彩色图标

- 原 5 枚文字胶囊徽章改为 16 枚彩色图标徽章（新素材位于 `assets/web/badges/`）：达成显示彩色原图并带绿点标识，未达成用 CSS 灰度显示。
- 鼠标悬停显示自定义提示卡（名称、说明、进度、已获得状态），同时保留原生 `title` 兜底。
- 新增 9 枚徽章：连续15日、连续30日、AI诊断、BIC-QA、数据源5+/10+/50+、数据库类型2+/5+/10+/15+；达成数据分别来自巡检日历、数据源接口、AI 诊断历史与 BIC-QA 配置，异步加载完成后自动重绘。
- 九语言各新增 23 个徽章相关键，键集合与简体中文对齐。

## v26.11.26.0 (2026-11-26)

### 修复：DM 数据源首页实时监控连接数空图

- `_collect_dm` 三层兜底此前全用单数 `v$session`，而 DM8 实测只有复数 `V$SESSIONS`，活跃会话指标从未落库，首页误报「该实例类型暂不支持深采」。
- 改为 `SELECT STATE, COUNT(*) FROM V$SESSIONS GROUP BY STATE`：`ACTIVE` 优先，保留单字符 `R/W` 活跃、`I` 空闲的兼容口径；同时新增 `total_connections`，前端连接数取键列表同步纳入。

### 改进：SSH 隧道实例延迟改为「经隧道建立连接耗时」

- 隧道实例的数据库往往只在跳板机视角可达，直连原始 `host:port` 的 TCP 探针没有意义，此前每轮都写 `latency_ms = None`，响应延迟图永久空白。
- 统一采集器改在实际建连处（JDBC_ONLY / MongoDB / Redis / 通用连接分支）计时，写入 `latency_ms` 与 `latency_source='tunnel_connect'`；`collect_one()` 独立调用仍保持原行为，兼容脚本与测试。
- 首页两处延迟渲染按 `latency_source` 切换标题、状态栏前缀与空态文案，区分「直连 TCP 延迟」和「隧道连接耗时」两种口径，9 语言补齐对应键。

### 品牌与文档

- 登录页品牌区加入中文全称「小浣熊智能数据库巡检平台」，`RaccoonX` 的 `X` 与首页一致使用主题绿，特性区扩为 4 条竖排。
- README 中英文文末新增「在星光之下，继续前行 / Under the Stars, We Keep Going」叙事段落，版本徽标同步至当前版本。
- 九语言键补齐：繁体中文补 61 个历史缺键（按台湾用词），现各语言键集合与简体中文对齐。

## v26.11.25.0 (2026-11-25)

### 新增：首页巡检趣味化（浣巡夜行日志）

- 数据源库标雨：按已配置的数据源类型，从 `assets/db_logos` 上飘对应数据库真实图标；非 11 月常驻，11 月与生日层叠加；尊重减少动效偏好，可一键关闭并持久化。
- 巡检日历新增连续天数、最长纪录与五枚成就徽章（首巡 / 七日 / 五库 / 排雷 / 满分），进度直接显示；吉祥物按累计巡检分五级成长。
- 巡检完成后显示可换一条的数据库冷知识；月度战绩卡自动生成 PNG，白底 + 跟随当前主题的玻璃质感卡片，支持先预览再下载。
- 新增 `GET /db_logos/<filename>` 路由对外提供数据库图标，文件名白名单校验防目录穿越。
- 修复近一年巡检日历顶部首月与次月标签（如「11月12月」）重叠：跨度不足两周的首月省略，相邻过近的标签错行显示。
- 九语言补齐全部新增文案键。

## v26.11.23.1 (2026-11-23)

### 修复：标准 PostgreSQL 数据源配置未作用于监控采集

- 数据源中配置的 JDBC 驱动版本此前只用于测试连接与巡检；实时监控与监控大屏对标准 `pg` 仍走 psycopg2 原生路径，配置项被忽略，且实例未存库名时会回落到用户名，报 `FATAL: database "<user>" does not exist`。
- 标准 `pg` / `postgresql` 接入既有 JDBC 批量子进程通道：连接器用 `org.postgresql.Driver`，驱动版本与库名按数据源配置透传，库名缺省为 `postgres`；首页深采、连接会话、慢查询与大屏指标共用同一轮批量结果，主进程仍不启动 JVM。
- `connection_factory` 保留 pg 默认库映射，供仍直调该工厂的独立调用方保持一致口径。

## v26.11.23.0 (2026-11-23)

### 修复：SQL Server 2008 R2 大屏连接采集报「列名 'database_id' 无效」

- `sys.dm_exec_sessions.database_id` 是 SQL Server 2012+ 才引入的列，2008 R2（10.50.x）引用会抛 Msg 207，导致连接会话采集失败、大屏节点被误判为异常。
- 连接会话 SQL 改用 `sys.dm_exec_requests.database_id`（2005+ 全版本支持），空闲会话退回 `DB_NAME()`；已核对 JDBC 批量通道 18 条 SQL，无其它版本敏感列。

### 新增：SSH 配置显式提示 Windows 前置条件

- 数据源弹窗、主巡检向导、服务器巡检、DM8 离线巡检四处 SSH 配置区统一提示：Windows 目标机需先安装并启用 OpenSSH Server，SSH 用户名默认 `root` 需改为实际账户（如 Administrator）。
- 新增 `webui.ssh_windows_hint`，9 种语言全部补齐；数据源弹窗为动态 DOM，改用直接 `i18n()` 拼接保证切语言生效。

## v26.11.22.1 (2026-11-22)

### 新增：监控大屏接入 10 套主题

- 大屏原本是独立全屏页、仅一套硬编码深色，且变量名与主界面不同；现补齐 10 组 `[data-theme]` 变量块，配色与主界面、登录页逐主题对齐。
- 图表色板原本硬编码在 JS 的 `C` 对象（ECharts 与拓扑 canvas 全走它），改为 `syncPalette()` 从 CSS 变量回填，切换主题后复用 `refresh(lastOverview)` 整屏重绘；`<head>` 前置脚本先落 `data-theme`，避免首屏闪一下深色。
- 顶栏新增主题下拉，与主界面共用 `localStorage['dbcheck-theme']`，在主界面选好后打开大屏自动跟随；文案复用既有 9 语言 `webui.theme.*`，无需新增翻译键。

### 新增：宿主资源不可用时回退 QPS 趋势

- 宿主四项指标均不可用且节点 `spark` 至少有两个点时，直接复用已有 `node.spark` 画 QPS 迷你折线，并标注「宿主资源不可用 · QPS 趋势」；没有 spark 仍保留原提示。不新增采集与接口。

### 优化：主题扩展至 10 套四字名

- 主界面与登录页新增玄溟深蓝、墨玉翠影、钛银冷灰、影青浮玉、云钛凝霜、丹霞绯紫 6 套，连同原 4 套统一为四字名。
- 亮色主题用共享覆盖层处理浮层、按钮、悬停、进度槽与 spinner 的历史硬编码色；登录页与监控大屏同步接入。

### 优化：界面作者名统一为 Jack Ge

- 底栏、关于页、分享报告页脚与贡献者墙作者徽章统一显示 Jack Ge；贡献者快照新增 `display_name`，GitHub 登录名只用于头像与链接。
- 保留源码许可署名 `fiyo (Jack Ge)`、仓库 URL 与联系邮箱（属账号标识与法律署名，不是界面展示名）。

### 验证

- `compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 4 个页面 27 段内联 JS `node --check` 全过；无头浏览器逐套核对 10 套主题计算样式；测试客户端确认底栏与关于页署名、`/api/contributors` 作者展示名及分享页模板；`git diff --check` 干净。

## v26.11.22.0 (2026-11-22)

### 新增：监控大屏按数据源分组筛选（#67）

- 实例状态矩阵筛选条右端新增分组按钮组（「全部环境」+ 全部分组），选项直接复用数据源管理已有的 `group` 字段，不另建环境配置；选择记入 `dbcheck-screen-group`，刷新大屏自动沿用。
- 过滤落在聚合层 `assemble_overview()` 的 nodes 上：KPI（在线数 / 告警 / QPS / TPS）、实例矩阵、健康矩阵、告警滚动条、表空间与宿主资源全部同步按当前分组展示，后台采集、告警规则及通知逻辑不变。
- 实时全局趋势在分组模式下按本组节点 spark 逐点重算；历史回放趋势由后端按组内实例 iid 聚合。切换分组时清空宿主折线缓冲并按组内 iid 回填，避免混入其它环境的历史帧。
- 分组被删除时自动回退「全部环境」；9 语言补齐大屏文案。

## v26.11.20.2 (2026-11-20)

### 修复：实时慢查询数据源下拉出现裸实例 id

- 统一采集器在实例暂时连不上时会写入一条 `ts=0` 的 pending 占位帧（`conn` / `slow` 为空、无 label），旧逻辑无条件把它收进数据源列表，再用实例 id 当显示名，于是下拉混进 `66ee195b-84d` 这类 UUID。
- 现在两个监控接口共用 `_monitor_frame_label()`：优先取帧内 label，缺失时按 instance_id 回查实例配置的 `name (host:port)`，极端情况才退回 id；同时过滤无错误、无数据的 pending 占位帧，带错误的失败帧照常保留。数据源显示与实例连通性解耦，down 的实例不再"名字消失"。

### 新增：四套主题统一切换，登录页同步

- 主题入口从循环图标按钮改为下拉选择：深海青绿 → 极简白 → 浣熊琥珀 → 晨曦琥珀。显式限宽 88px，修正全局 `select{width:100%}` 把顶栏下拉撑满整行的问题。
- 新增第四套亮色主题「晨曦琥珀」：暖白渐变底 + 琥珀强调色，侧栏/顶栏/卡片使用毛玻璃与柔和投影，背景光斑缓慢漂移、卡片 hover 轻浮起，遵循系统「减少动态效果」设置。历史硬编码青绿/深蓝按主题覆盖为琥珀，监控徽标与饼图配色改用主题变量/亮色判定。
- 登录页此前只有暗/亮两态按钮，现补齐同一套四主题下拉与完整配色（品牌区、毛玻璃登录卡、表单、按钮、演示账户、页脚），并把特性图标与状态圆点的青绿硬编码改为琥珀。两处共用 `dbcheck-theme` 存储，切换保持连贯；9 语言补齐下拉文案。
- 版本号引用同步更新，`deploy/Dockerfile` 构建默认版本从 `26.11.20.0` 一并补齐。

## v26.11.20.1 (2026-11-20)

### 新增：巡检报告健康评分卡图片

- 报告数据里已有的 `health_score` / `risk_count` / `risk_level` 现在可一键导出 1080×1080 评分卡图片：圆环总分 + 等级徽章 + 高/中/低风险三卡 + 品牌行；画布内不使用 emoji，规避旧系统字体缺字方框。
- 两个入口：巡检完成页（拉任务状态取数）与历史报告列表（直接用报告列表现成字段）。纯前端 Canvas 渲染 + `toDataURL` 下载，零后端接口、零打包改动。
- 9 语言各补 9 个键，按惯例末尾 `update({...})` 追加，不动已有内容。

### 新增：贡献者墙（与捐赠鸣谢物理分区）

- 数据实证：GitHub contributors API 仅 4 条（含 bot 与作者），合并 issues / PR 作者后共 43 位参与者，其中 **3 位代码 / PR 贡献者**（含作者 `fiyo`，20 次 commit 全项目最多）与 **40 位 issue 反馈者**。
- 墙内按 `kind` 分两组展示、各带小标题与人数；作者徽章带「作者」标签。数据来自随包 `contributors.json`，软件侧走只读 `/api/contributors`（无后台线程），官网侧静态 JSON；只放行合法 GitHub 登录名、URL 本地拼装防跳转钓鱼。
- 与捐赠者文字云**物理分区、叙事分离**：文字云只记名字、不排名不计数；贡献者墙按实际贡献类型分开列，两类不混合排名。

### 优化：面向用户文案统一为 RaccoonX 品牌

- 370 处 `DBCheck` → `RaccoonX` 面向用户文案替换：CLI banner、报告标题、登录标题、AI 助手欢迎语、驱动提示，覆盖 9 语言主 i18n 与 skill i18n 副本。
- 保留白名单：GitHub 仓库 URL、作者邮箱、Apache 许可、静态文件名、授权密钥占位，以及**所有 URL 内的 DBCheck**（atomgit 驱动下载源，误改会让驱动下载失效）。

### 修复：评分卡按钮对比度与作者手记侧栏

- 巡检完成页评分卡按钮新增时漏写 `.report-dl-scorecard` 背景色，落回默认浅底配白字导致几乎看不清；补深紫底 `#6D28D9`，与同组 Word / PDF / 分享三色区分。
- 作者手记页删掉右侧目录（DOM / CSS / 跳转函数一并清理），收款码小卡片置顶，捐赠云与贡献者墙上移，贡献者墙不再藏得深。

### 验证

- 三步验证：`compileall -q modules web_templates i18n` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 专项断言：9 语言键覆盖 MISS=0；评分卡 Canvas 三种分数场景渲染全过；`/api/contributors` 返回 43 = 3 + 40 且唯一作者为 `fiyo`（code 组）；侧栏 DOM 顺序断言通过；两处页面内联 JS `node --check` EXIT=0；Node stub 实跑分组渲染人数 / 计数 / 显示隐藏 / 作者标签全对；保留 URL 与下载链接完好；`git diff --check` 干净。

## v26.11.20.0 (2026-11-20)

### 修复：sqlserver_jdbc 在监控采集中误走 pyodbc 导致大屏误判宕机

- 反馈场景：数据源选 `sqlserver_jdbc`、JDBC 测试连接通过、数据库实际存活，但首页实时监控报「深采失败：(01000, [unixODBC][Driver Manager]Can't open ...)」，监控大屏判宕机并触发探活告警。
- 根因：`sqlserver_jdbc` 在**监控采集链路**漏配 JDBC-only 分派，落进 `connection_factory.SQLSERVER_FAMILY` 走 pyodbc，中心机缺 SQL Server ODBC Driver 即报 `Can't open`；`_error_stage` 未列该白名单，默认归 `connect` → 大屏 `down`。测试连接与巡检走 JDBC 插件（自带 mssql-jdbc jar，不依赖系统 ODBC），因此「测试过、监控挂」。此前 `oracle_jdbc` / `uxdb_jdbc` 已纳入 JDBC-only，唯独 `sqlserver_jdbc` 漏了。
- 修复：`engine.py` 的 `JDBC_ONLY_TYPES` 纳入 `sqlserver_jdbc → (sqlserver_jdbc, sqlserver)`，首页与大屏的连接采集改走 `jdbc_collect_cli` 批量子进程；`connection_factory.py` 在 pyodbc 分支前加 JDBC 插件分支，参数与测试连接同口径；`metrics_collector.py` 的 `JVM_METRICS_DB_TYPES` 纳入该类型，三条 SQL Server 深采 SQL 抽为模块常量并与 `DEEP_METRIC_SQLS` 共用同一对象，保证批量投影字面量零漂移。两条采集路径均不再触碰 pyodbc。

### 修复：SSH 隧道空主机回退漏在数据库链路，PG 大屏误判宕机

- 反馈场景：PG 数据库实际存活、宿主资源有数据，但首页报 `connection to server at "172.16.1.69", port 15400 failed`，大屏判宕机。该报错是 psycopg **原始地址**直连文案（走隧道应显示 `127.0.0.1:<local_port>`），证明数据库隧道根本没建。
- 根因：同一份存量配置 `ssh_tunnel=1 + ssh_host=''`（UI「SSH 主机地址」只有占位文案「与数据库主机相同」，留空存成空串）被两条链路区别对待——宿主采集侧上一版已回退数据库主机（故宿主 `/proc` 有数据），但数据库隧道侧 `uses_db_tunnel()` / `should_use_db_tunnel()` 仍要求 `ssh_host` 非空，判 False 后静默直连跳板机后面不可达的内网地址，最终被判 down。这违背了「显式开启隧道即期望走隧道、失败要抛错、绝不静默回退直连」的既定语义。
- 修复：`should_use_db_tunnel()` 增加可选 `db_host` 回退源（不传时保持原判定），`build_db_ssh_tunnel()` 用回退后的主机建隧道，覆盖测试连接、巡检等只调 build 的入口；`connection_factory.uses_db_tunnel()` / `resolve_endpoint()` 同口径回退，AI 助手 / SQL 审计执行计划 / JDBC 子进程三处调用点补传回退源，全仓 5 个业务调用点对齐。显式开启隧道却连回退源都没有时改为清晰报错，不再静默直连。
- 边界：本修复只覆盖 `ssh_tunnel=1` 但 SSH 主机留空的场景；未开隧道开关的实例仍按配置直连，需在数据源配置中显式开启「通过 SSH 隧道连接数据库」。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 专项断言：三处 JDBC 类型集合纳入 `sqlserver_jdbc`、3/3 深采 SQL 进批量集合、批量 SQL 共 18 条含 conn/slow/maxconn/深采、`BatchResultConnection` 投影 + `_collect_sqlserver` 经代理拿到 `sessions_running=5`、连接工厂 mock 命中 JDBC 插件分支未落 pyodbc；隧道侧 6 组断言（回退 / 显式优先 / 无回退源原语义 / 未开不启用、`uses_db_tunnel` 回退、build 用回退值建隧道、`resolve_endpoint → 127.0.0.1:54321`、无主机抛错不静默直连、未开隧道仍直连）全过；`git diff --check` 干净。

## v26.11.19.1 (2026-11-19)

### 修复：宿主资源采集的 SSH 主机空值判定

- 反馈场景：数据源「启用 SSH 系统信息采集」已开，首页实时监控与大屏「宿主资源」仍报「未配置 SSH」。实际只是恰好命中该配置组合，`oracle_jdbc` / Oracle 11g 与 JDBC 通道无关。
- 根因三处串联：数据源弹窗的 SSH 主机输入框只有占位文案「与数据库主机相同」，保存时把空串原样提交；`update_instance()` 允许 `ssh_host` 被空串覆盖；`_resolve_ssh()` 要求 `ssh_host` 非空，于是 `ssh_enabled=1 + ssh_host=''` 被判成未配置。报错文案全仓只有一处，首页与大屏读同一份统一存储，故两边一起失效。
- 修复：`_resolve_ssh()` 在 `ssh_host` 为空时回退实例数据库主机，落实 UI 明示语义，**存量数据无需重新保存即生效**；显式填写的 SSH 主机仍然优先。`saveDatasource()` 保存时把空值落成数据库主机，新配置不再产生该组合。

### 修复：旧版 Windows 系统上的缺字图标

- `🪟`（U+1FA9F，Unicode 14.0）在旧版 Segoe UI Emoji 无字形，数据源弹窗提示、首页「Windows 服务资源」标题与 SQL Server 图标 fallback 均渲染成缺字方框。
- 数据源弹窗与首页两处换成兼容性广的 `💻`。大屏 SQL Server 图标本就有 `/sqlserver.png`（`DB_LOGO` 已收录，`_jdbc` 后缀经 `dbKey()` 去后缀也能命中），画布正常路径走 PNG；仅 PNG 加载失败时回退纯文字 `SQL`，彻底不依赖新版 emoji 字形。回退绘制按 ASCII 判定用 11px，避免压到右侧实例名。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 专项断言：`_resolve_ssh()` 回退 / 显式优先 / 未开启 / 全空四态全过，mock 远端采集证明不再走「未配置 SSH」分支；全仓 `🪟` 零命中；两个页面相关 JS 块 `node --check` EXIT=0；`git diff --check` 干净。

## v26.11.19.0 (2026-11-18)

### 重构：监控采集收敛为「单一采集器 + 统一时序存储」

- 先厘清事实：改造前首页实时监控、`MonitorEngine`、监控大屏各有独立常驻循环（APScheduler 30s / 10s / 15s），三套存储互不相通，首页并不能直接复用大屏数据；且 `MonitorEngine` 每条 SQL 各建一次连接，同一实例 30s 内被重复握手 10~20 次。属于确实存在的三重重复采集，不是改个读取接口能解决的。
- 新增 `modules/monitor/unified_collector.py` 作为**唯一**后台循环（15s），配套 `unified_store.py`（内存最新帧 + `metrics_snapshot` 时序表）、`connection_scope.py`（每实例每轮一次 `bind/borrow`）、`connection_factory.py`（统一建连与错误分级）。首页深采 / 连接数 / 慢查询 / 大屏四组 SQL 共用一条连接，一次写入同一帧 `{home, screen, conn, slow}`，首页与大屏读同一份数据。
- `MonitorEngine` / `ScreenCollector` / `MetricsCollector` 降级为**只读投影适配器**：删除各自后台线程与内存缓冲，`start()` 幂等委托统一采集器，所有 API / socketio / 前端契约不变。`modules/web/app.py` 三个启动点收敛为一个 `UnifiedCollector.start()`，关停路径同步兜底。
- 速率口径不变：`ScreenCollector._apply_rates()` 改为纯函数，仍使用 15s 原始 counter 差值与 `DT_MIN_RATIO`，计数器重置 / 尖峰防护保持原语义；`DEEP_METRIC_SQLS` 与深采 SQL 字面严格一致。
- 效果：常驻循环 3→1、存储 3→1、单实例单轮建连 10~20→1（JDBC 为一次批量子进程）。

### 补全：所有数据库类型的 SSH 隧道采集覆盖

- 统一连接工厂按 `ssh_tunnel + ssh_host` 建 `build_db_ssh_tunnel()` 并把端点改写为 `127.0.0.1:local_port`，`ManagedConnection` 保证连接与隧道同生命周期关闭；Oracle / PG / SQLServer 的 query-only 错误纳入 `_error_stage` 白名单，不再把 SQL / 权限错误误判成实例宕机。
- **MongoDB**：补 `directConnection=true` 与隧道 URI，首页深采与大屏共用同一条客户端连接。此前 Mongo 的两条采集链路历来未走隧道，工厂里甚至存在「隧道白建但 URI 仍用原 host」的缺陷。
- **Redis / redis-cluster**：单机改走隧道端点；集群用 redis-py(>=5.0) 的 `address_remap` 为每个成员懒建隧道，成员共享一个 `TunnelGroup`，异常路径统一关闭。
- **JDBC 与自定义 `jdbc_url`**：子进程新增 `_rewrite_jdbc_url_for_tunnel()`，覆盖 `//host:port`、`@host:port:SID`、TNS `HOST/PORT`、SQLServer 分号 URL；`jdbc_metrics_cli` 同步透传隧道参数。多主机 / 故障转移 URL 明确报错，不静默直连源库。
- 已知边界：Mongo `srv` / `replicaSet` 配隧道会明确报错；redis-cluster 需 `redis>=5.0.0`；多主机 JDBC URL 需手工改为单主机。

### 改善：宿主资源「历史数据」标识与数据库状态徽标

- 宿主采集与数据库探测解耦：节流命中缓存时不再用当前帧时间戳覆盖真实采样时刻；新增 `host_stale` / `host_sample_ts` / `host_age_s` / `host_last_ok_ts` / `host_error`，采集中断时显示「历史数据 · 最后采样时刻」，迷你折线停在最后一个真实点，不再追加伪新点。九语言补齐 `webui.screen_host_stale*`。
- 大屏「宿主资源」与首页「数据源名称」后新增**数据库状态徽标**（ok/warn/crit/down/pending/unsupported 六态）：数据库不可达时一眼可见「宕机」，正常态淡化；tooltip 附带错误详情与 cooldown 信息，宿主 stale 不影响徽标判定。
- 口径说明：部署在中心机本机 Docker 的实例，宿主资源采中心机本机保持不变——数据库宕机而主机正常时宿主指标依旧有效，本版只让「数据库已宕机」这个事实在图表里可见。

### 其它

- 鸣谢名单新增 C*d；收款码旁增加「可在支付备注留昵称」提示（九语言）。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 进程内常驻采集线程仅 `unified-collector` 一条；9 个监控 API / 页面返回 200；`node --check`、DOM 单元、`verify_issue64_shutdown_cleanup.py` ALL PASS、`git diff --check` 干净。
- 未做真实多库型 SSH 隧道 / redis-cluster 实连回归（依赖外部环境），升级后建议按各自环境抽测。

## v26.11.17.2 (2026-11-17)

### 加固：反向代理部署下的登录稳定性与文案防污染（issue #66）

- **反向代理感知**：新增 `DBCHECK_PROXY_TRUST` 环境变量（默认 1 层，双层 Nginx 设 2，直连暴露设 0 关闭）。此前未启用 ProxyFix，Flask 只能看到直连 socket 的 `http` + `127.0.0.1`，代理后 scheme 失真会影响 Cookie 与重定向判定、加剧代理场景掉登录；现按可信层数接管 `X-Forwarded-For` / `X-Forwarded-Proto`，且不启用 `x_host` 以防 Host 头伪造污染。
- **登录文案白名单**：登录页此前无条件把登录接口响应的 `msg` 原样显示，导致反向代理 / 网关 / SSO 若拦截请求返回自定义文案（如 issue #66 的「用户凭证已过期」，官方代码全历史均无此文案）会污染登录页、误导排查。现新增 `safeLoginMsg()`，仅放行后端中文契约文案与当前语言 i18n 等价文案，其余统一降级为通用「登录失败」，兼容多语言界面。
- **密钥固定提示**：`DBCheck_SECRET_KEY` / `JWT_SECRET` 未显式设置而自动生成随机值时，启动打印醒目 `[SECURITY]` 告警，提示容器重启会导致会话与 JWT 全部失效、需在环境变量中固定；显式设置则完全静默，不改变任何行为语义。
- 注：本版仅为加固，issue #66 的根因仍需在用户侧按两条 curl 对比判定（另未贴出的代理层或第三方镜像来源），本版让用户不再被中间层文案误导，并消除代理下 scheme 失真与重启掉登录的隐患。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 加固专项 9 项全过：ProxyFix 默认接线 / `trust=0` 不接 / `trust=2` 层数与 `x_host=0`、密钥提示开关、登录文案白名单中英文放行与拦截。

## v26.11.17.1 (2026-11-17)

### 修复：打包版多库型巡检找不到巡检模板库 inspection.db

- 根因是 #66 数据路径分离后同一进程存在两套路径：`paths.py` 定义 `INSPECTION_DB=<exe>/data/inspection.db`（包外持久、升级不覆盖），而核心引擎与 12 个 JDBC 插件沿用的 `PROJECT_ROOT/data/inspection.db` 在 frozen 下指向 `<exe>/_internal/data/`（只读资源包内、发布时不含该目录）。源码环境两套路径重合，故只有 tar / zip 包用户复现「inspection.db 不存在」。
- 统一改走路径单一真源 `paths.resolve(paths.INSPECTION_DB, <旧路径>)`，保留旧路径作回退以兼容升级前残留的自定义模板：
  - 核心 `modules/inspection/engine.py` 3 处（get_template_id / collect_data / _load_chapters_from_db）；
  - `oracle_jdbc` 两份历史引擎各 3 处（零引用拷贝，一并对齐防后续启用踩坑）；
  - 6 类 × enabled/available 共 12 个插件 `main_plugin.py` 的章节加载（函数内局部 import，规避动态加载的 sys.path 时序）；
  - `main_oracle_full.py` 2 处、`server/inspect.py` 阈值默认路径与相对路径锚定、验证脚本 `verify_oceanbase_log_disk.py`。
- 未改 spec / 启动复制方案：#66 明确用户数据与分发包分离，把 data 塞回包内会导致升级覆盖用户数据（密码 / 数据源 / 巡检历史），属倒退。

### 修复：缺库不再静默产出「成功」的空报告

- `collect_data` 正常返回 `(True, version)`、连接失败返回 `(False, version)`，但模板库缺失或加载异常时原先只打印一行再 `return self.context`——此时 context 只有 `version` 一个键，返回类型还与两条正常路径相反。`CompatWrapper.checkdb` 忽略返回值直接读 context，CLI / 定时任务因此照常生成空报告并标记成功，AI 还在空数据上给出通用建议。
- 新增 `InspectionTemplateUnavailableError(RuntimeError)`：缺库与模板加载异常统一抛错，消息带**实际解析路径**与打包版修复提示；加载异常用 `raise ... from e` 保留原始异常链。Web 巡检任务的既有 try 会捕获并标 error + emit 前端，CLI / 调度器走失败路径，不再产出误导性空报告。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 路径专项四套全过：核心引擎 9 项（模拟 frozen 下包外库优先命中、旧残留回退、缺库安全返回）、oracle_jdbc 引擎 8 项、12 插件批量 18 项（模拟 `_internal` 指向下仍命中包外库）、大屏 Oracle 19 项、分级 P2 36 项。
- 模板失败语义专项 9 项全过：异常类型、缺库抛错含路径提示、损坏库抛错保留异常链、正常库仍返回 `(True, version)` 且采到模板 SQL。验证脚本 `verify_oceanbase_log_disk.py` 实跑 87 PASS / 0 FAIL。

## v26.11.17.0 (2026-11-17)

### 修复：监控大屏连接 Oracle 11g 失败（SYSDBA 属性被丢弃）

- 数据源测试连接、巡检、首页实时监控与监控大屏走的是两套 JDBC 建连实现：前三者的 `internal_logon=sysdba` 经 `java.util.Properties` 送达驱动，而大屏采集子进程落 `jaydebeapi` 分支时把 `properties` 整个丢弃，SYS 账号退化为普通登录 → `ORA-28009`，再被吞成「数据库连接或查询异常」的通用提示。
- `modules/jdbc_connector.py` 在有 `properties` 时改用 dict 形态 `driver_args`（自动补 user/password），并补显式 `registerDriver`；无 `properties` 时保持原 `[user, password]` 序列，其它数据库零影响。`build_jdbc_url` / `open_jdbc_connection` 新增 `sid` 形参，`use_sid` 时按 `sid → service_name → database` 取值，EZConnect 服务名回落也认 `sid`，与数据源测试口径对齐。
- 补充 `ORA-28009` / `12514` 系 / `01031` / `00942` / `No suitable driver` 等错误映射；未命中已知模式时通用文案附带原始异常首行（160 字截断），大屏卡片可直接看到具体 ORA 码，不必翻服务端日志。

### 修复：大屏不再把 SQL / 权限错误误判为实例宕机

- 采集异常新增「阶段标记」：`connect`（真连不上）与 `query`（已连上但 SQL 执行失败）。引擎把建连与执行拆开包装，JDBC 子进程每条 SQL 的结果透传 `stage`。
- 大屏快照对 `err_kind='query'` 判 `warn` + `degraded`（不判 `down`、不触发宕机告警），错误仍保留在 `err` / `conn_err` 供下钻；`connect` 维持原 `down`；旧数据无标记时保守按 `down`。末尾跳过阈值派生，避免空指标把状态改回 `ok` 假绿。因此监控账号缺 `SELECT_CATALOG_ROLE` 导致的 `ORA-00942` 不再显示成连接失败。

### 修复：原生 oracle 类型大屏补 11g thick 回退

- `modules/oracle_conn_test.py` 新增 `thin_error_needs_thick()` 与 `ensure_oracle_thick()`：进程级状态 + 锁 + 结果缓存，客户端库按「已 thick → PATH → `drivers/oracle_client/<平台>` → 配置项」顺序探测，每次初始化带 6s 硬超时防 DLL 加载挂死，失败给出「改用 Oracle (JDBC)」引导。
- 大屏 `oracle` 分支 thin 连接失败且命中 11g 特征时初始化一次 thick 并重试。`init_oracle_client()` 是进程级全局，初始化后本进程所有 `oracledb` 连接都会走 thick（对 12c+ 兼容）；生产环境连 11g 仍首选 `oracle_jdbc`。

### 改善：大屏「宿主资源」面板行高与滚动体验

- 每行高度收敛到 **68~150px**：实例数量适中时仍均分剩余空间，但封顶避免 1~2 个实例时迷你折线被纵向拉到 400~800px 的变形巨幅曲线；条数多时保留 68px 下限并在列表内滚动，实测 40 条无重叠。
- 表头改为 sticky 吸顶（滚动后 CPU% / 内存% / Swap% / Load1 列标签不消失），滚动条由 4px 深蓝加宽提亮到 6px，并补 Firefox `scrollbar-color`。
- 顺带修复历史列错位：来源列由 `auto` 改为定宽 60px，表头与数据行四个数值列此前整体偏移 23px。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- Oracle 链路专项 19 项断言全过（URL 5 场景、`internal_logon` 透传、无 properties 回归、ORA 文案、真实入口参数链路）；大屏状态与 thick 回退专项 36 项断言全过（阶段分类、stage 透传、状态 5 场景、幂等 / 失败降级、oracle 分支 3 场景）。**无真实 Oracle 11g 环境，未做实连**。
- 大屏布局用 Chrome 无头浏览器实测 1/2/5/8/12/20/40 条、三种分辨率、混合不可用行：行高 68~150px、相邻行重叠 0、滚动后表头偏移 0、列对齐偏移 0。

## v26.11.16.0 (2026-11-16)

### 新增：数据库巡检历史支持按日期过滤

- `reports` 页新增起 / 止日期输入与「今天 / 近 7 天 / 近 30 天 / 全部日期」快捷按钮，与原有的数据库类型过滤**叠加生效**；筛选栏实时显示「按 X 筛选 · 共 N 份报告」，无匹配结果时显示专门的空态提示。
- 起始日期晚于结束日期时自动收敛为单日查询，避免 silent 空列表；点「全部日期」清除筛选，切页后筛选状态保留。

### 新增：首页「近一年巡检」热力图点击跳转到当天记录

- 日历格子改为可点击（指针光标 + hover 描边），事件委托实现「点某天 → 切到数据库巡检历史 → 自动按该日筛选」；tooltip 与标题区补「点击查看当天报告」提示。灰色无巡检的格子同样可点，会展示当日空结果，不再出现「有色块却查不到记录」的落差。

### 改善：报告日期与热力图统一口径

- 后端 `get_reports()` 为每份报告新增 `date` 字段，取值优先级为 **评分历史 `inspection_history.inspect_time` → 文件名时间戳 → 文件 mtime**，与热力图严格同源。此前报告列表只有文件 mtime，跨天补生成或修改文件会与热力图对不上。
- 文件名兜底正则同时兼容 `20261114_224918`（下划线分隔）与 14 位连续时间戳、`2026-11-16` ISO 写法。
- 新增 11 个界面文案键并补齐 9 种语言，避免 `/api/i18n` 无中文回退时缺文案。

### 改善：统一「支持开发」赞助合规文案（9 语言）

- WebUI「作者手记」补齐自愿支持、非公益募捐、无对价、不影响 issue 处理顺序、名单可退出、款项用途等说明，与官网口径一致；出厂鸣谢名单补齐为 16 人，与官网 `donors.json` 对齐。
- 9 个 `i18n/*.py` 各同步 6 个键（4 改 2 新），行尾统一 CRLF。

### 官网：商业支持报价改为「支持开发」

- 移除三档服务报价与 SLA 承诺，改为微信 / 支付宝双码自愿支持区块；新增「心形文字云 + 依次入场 + hover 微光」鸣谢名单，不按金额分档、不写权益。收款码复用主仓原图。
- 双官网 `version.json` 同步至本版本，CNAME 保持各自独立。

### 验证

- 三步验证：`compileall -q modules web_templates i18n` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 日期链路：本机 26 份真实报告的 `date` 与评分历史全部一致、零偏差；三条来源优先级与非 docx 排除逐项验证；Chrome 无头浏览器用真实提取函数跑 19/19 PASS（371 格渲染、点击切页、单日 / 区间 / 清除 / 空态、类型叠加、起止收敛、快捷按钮）。
- 脚本语法：全部 JS 块去 Jinja2 后 Node `--check` 通过；9 语言新键 17/17 齐全。

## v26.11.15.0 (2026-11-15)

### 新增：远端 Windows 服务 CPU / 内存采集（完整 PowerShell 通道）

此前宿主采集只能得到整机指标或 Linux 进程指标，Windows 服务仅能看运行状态。本版本新增独立的远端 Windows PowerShell 采集通道，可按服务维度查看 CPU 与内存占用。

- **采集脚本**：新增 `modules/pro/remote_host_windows.ps1`（纯 ASCII，PowerShell 3.0+ / 5.1 兼容），经 SSH stdin 喂给远端 PowerShell 执行；CIM 优先、无 CIM 时回退 `Get-WmiObject`；`Win32_Service` → PID → `Get-Process`，两帧 `TotalProcessorTime` 差分算 CPU 百分比，`WorkingSet64` 取工作集内存。配置通过 base64 UTF-8 JSON 注入，避免非 ASCII 在 stdin 按 ANSI 解码时乱码。
- **服务筛选与 OS 分流**：数据源新增 `host_os`（`auto` / `linux` / `windows`）与 `monitor_services`（逗号 / 分号 / JSON 数组 / 通配）；`auto` 先试 Linux `/proc` 采集，无有效输出时在同一 SSH 连接内回退 Windows PowerShell；留空服务名时自动识别常见数据库服务，显式点名时 Manual 停止也计入异常。
- **告警与展示**：`metrics_collector.py` 新增 `service_stopped` / `service_mem_high` 两条规则，阈值复用 `modules/monitor/monitor_thresholds.json`；指标来自实时监控快照、不进巡检 context，因此不新增 YAML 规则以免产生永不触发的死规则。首页宿主面板新增服务表格与告警区，监控大屏行标题追加服务汇总。
- **口径限制**：Windows 没有原生「按服务」CPU 计数器，采集值为服务对应进程的 CPU / 工作集；`svchost.exe` 等共享宿主进程在结果中标注 `shared_process`，不可精确拆分到单个服务。

### 修复：存量实例库缺列时数据源整表不可读写

- `modules/pro/instance_manager.py` 把建表 DDL 收敛为模块级唯一出口，新增按 `PRAGMA table_info` 自动补齐所有缺失列的通用迁移，读库与写库双路径生效。此前迁移仅逐列手写 `ALTER` 覆盖历史新增列，而写库是 `DELETE` + 42 列全量 `INSERT`，一旦缺任何一列（如基础列 `password`）就整表抛异常；读库的 `ORDER BY created_at` 缺列报错又被静默吞掉，导致数据源一行都读不出来。
- 顺带修复 `MetricsCollector._last_host` 从未初始化，导致 `_compute_host_rates()` 抛异常被静默吞掉、磁盘速率不产出的问题。

### 改善：巡检报告封面启用 RaccoonX 品牌 logo

- 报告封面此前取 `assets/brand/` 下的旧盾牌图，与 Web 端已启用的 RaccoonX 新 logo 不一致。统一品牌目录与 skill 脚本目录下的两份 logo 副本为新图，所有封面引用自动生效（零代码改动）。

### 清理：移除从未使用的 Word 报告模板资产

- 核查确认根目录 `templates/` 与各插件 `templates/` 下的 42 个 `.docx` 全是死资产：代码只把路径赋给 `self.template_file` 后从未消费（无 `DocxTemplate` 调用），实际封面与章节由 `_fallback_render()` 用 python-docx 动态生成；模板文件本身只有静态封面骨架、零占位符。且旧逻辑在文件缺失时会自动重建目录和 docx，只删文件不删代码等于白删。
- 本次删除 42 个 docx 与 5 个空目录，清理 `engine.py` / oracle_jdbc / clickhouse_jdbc 的模板死代码、3 个打包 spec 的 `templates` 项、`.gitignore` 中为这批文件开的白名单例外，以及诊断脚本里的路径引用。报告行为零变化（见下方 A/B 验证）。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 报告零变化 A/B：动态加载上一版 `engine.py`，与当前版对同一份 mock 数据各生成一份 docx，两份均 242 段 / 3 表 / 内嵌图片一致，正文与表格文本差异 0；旧版会重建模板 docx，新版不再重建，封面嵌入的是新品牌 logo。
- 迁移：真实 40 列存量库 / 极简 6 列库 / 全新空目录三种形态，补列 → 新增 → 重启加载全通过；JSON 全量导出导入自动透传新字段。
- 远端采集：PowerShell 脚本语法 0 错误、真实执行输出单行合法 JSON；七组核心逻辑 mock 单测与「采集 → 告警 → 快照」端到端回归通过；脚本非 ASCII 字节为 0。

## v26.11.14.2 (2026-11-14)

### 新增：数据库经 SSH 隧道连接（GitHub Issue #64）

此前 SSH 仅用于服务器信息采集，数据库直连不经过隧道。本版本打通**所有**数据库连库入口，开启「🌉 通过 SSH 隧道连接数据库」开关后，数据库流量经由 SSH 隧道转发，源头数据库无需暴露端口到公网。

- **实例持久化**：`modules/pro/instance_manager.py` 新增 `ssh_tunnel` 字段（`instances` 表 `ALTER TABLE ... ADD COLUMN` 兼容存量库），保存数据源时落库；`api_pro_datasource_add` 写入开关。
- **WebUI 开始巡检**：修复数据源路径与手动路径之前漏透传 `ssh_tunnel`，导致 `ssh_info` 缺失、`should_use_db_tunnel()` 返回 False、JDBC URL 仍直连原始 host 的 bug（根因：`run_inspection_task` 提取 `ssh_info` 时实例 `db_info` 未带 `ssh_tunnel`）。
- **WebUI 测试连接**：`_conn_test_with_timeout` 建隧道改写 `host/port` 并 `finally` 关闭。
- **定时巡检**：`modules/web/scheduler.py` 从实例透传 `ssh_tunnel` 进 `ssh_info` + JVM/JDBC 子进程 payload。
- **首页实时监控 / 监控大屏**：`modules/monitor/engine.py` 与 `modules/monitor/jdbc_collect_cli.py` 调 `build_db_ssh_tunnel` 改写端点、`finally` 关隧道。
- **智能诊断中心**：①聊天路径两处构造 `db_info` 补拷 SSH 字段含 `ssh_tunnel`；②「深度巡检」专员 / 自治 DBA 闭环复检 / MCP `run_inspection` 走 `modules/intelligence/inspection_runner.py`，修复 `runner(db_info, inspector_name, None)` 把 `ssh_info` 写死 None 的问题——改为从实例提取 `ssh_info`（含 `ssh_tunnel` 等 8 键，与 `app.py:1544` 同口径）传入。
- **工作流编排 `inspect` 步骤**：`modules/sqlaudit/plan_analyzer/__init__.py` 的 `connect_instance` 原本直连原始 host，改为判 `should_use_db_tunnel` 后 `build_db_ssh_tunnel` 改写 `host/port`，隧道挂 `conn._ssh_tunnel`，`inspect_components.run_component` 的 `finally` 一并关闭防泄漏。
- **自治 DBA 分析器**：`modules/intelligence/db_executor.py` 的 `connect_instance`（slow_query / index_health / lock_tree / config_baseline 等）原本直连无隧道，改为入口建隧道、构造改写 `host/port` 的 `_db_info` 副本透传各 `_connect_*`，`conn._ssh_tunnel` 绑定，`close_instance` 一并关闭。
- **隧道底座**：`modules/ssh/tunnel_helper.py`（新建）提供 `should_use_db_tunnel` / `build_db_ssh_tunnel`；`modules/inspection/engine.py` 的 `BaseInspectionEngine.__init__` 统一改写 `self.host/self.port` 为 `127.0.0.1:local_port`，所有子类 connect 自动受益；`disconnect()` + `_close_ssh_tunnel()` 幂等关闭。**防双重隧道**：入口层建一次、不向下透传 `ssh_info`。
- **SSHTunnel 增强**：`modules/ssh/__init__.py` 支持 `ssh_key_password`（与 `key_filename` 同传 paramiko）。

### 说明：DM8 的 JDBC(Java) 驱动与本机 JVM 版本

隧道与 JDBC URL 是否走隧道无关 Java 版本。本机若 JVM 为 Java 8 而 `DmJdbcDriver11.jar` 是 Java 11 编译，会报 `UnsupportedClassVersionError`，此时 DBCheck 自动回退 `dmPython` 经隧道连成功、报告正常生成。要让 JDBC(Java) 路径本身成功，需装 JDK 11+ 或换 `DmJdbcDriver8.jar`。

### 验证

- 三步验证：`compileall -q modules web_templates` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- `app.py` 逻辑证伪：模拟保存实例 `db_info`，修复后 `ssh_info` 含 `ssh_tunnel=1` 且 `should_use_db_tunnel=True`，修复前为 `False`。
- 系统 Python mock 验证：`plan_analyzer.connect_instance` 与 `db_executor.connect_instance` 隧道场景改写 `host=127.0.0.1:local_port` 且绑定 `conn._ssh_tunnel`、非隧道场景保持原 host；`inspection_runner` inline 把 `ssh_tunnel=1` 传入 runner。ALL VERIFY PASSED。

## v26.11.14.1 (2026-11-14)

### 修复：OceanBase 巡检日志占位符未替换

- `modules/inspection/engine.py` 慢查询分析完成日志的 default 串误写为双花括号 `{{count}}`，导致 OceanBase 等未登记 `oceanbase_slow_query_ok` i18n 键的库，日志直接打印字面量 `{count}` 而非实际条数。改为单花括号 `{count}`，与 MySQL / Oracle 等现有键格式一致。此修复同时覆盖所有未登记该键的库（OceanBase / YashanDB / Vastbase / haloDB / UXDB / Kingbase / ClickHouse / MongoDB / Redis / DB2 / GBase 等）。

### 修复：Docker / Linux 下 Oracle 测试连接找不到 JVM

- `modules/jdbc_connector.py` 的 `_is_java_home()` 此前沿用 Windows 的 `bin/server/libjvm.so` 路径判定，而 Linux 上 `libjvm.so` 真实路径为 `lib/server/libjvm.so`（JDK8 在 `jre/lib/<arch>/server`）。后果是所有 Linux JVM（含 Docker 内 Debian `default-jre-headless` 的 `java-17-openjdk-amd64`）一律被判非法，Oracle 纯 JDBC 连接失败。`_is_java_home()` 改为平台相关路径，并扩展 `detect_java_home()` 的 glob 扫描覆盖非标准 JDK（Kona / Dragonwell / Bisheng / Oracle 等）。

### 改善：内置巡检模块缺失时给出清晰报错

- `modules/web/app.py` 在 `modules.entrypoints.<module>` 导入失败时，返回明确提示「巡检模块缺失…请确认 DBCheck 安装完整」，便于排障。

### i18n

- 补齐 9 语言（zh / en / zh_tw / ja / ko / es / fr / de / ru）的 `oceanbase_slow_query_analyzing` / `oceanbase_slow_query_unavailable` / `oceanbase_slow_query_ok` 键，OceanBase 等非中文 locale 下慢查询日志显示对应译文而非回退中文。

### 验证

- 三步验证：`compileall -q modules web_templates scripts` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- `_is_java_home` 模拟 Debian JRE17 / JDK8 布局均识别为 True，非 JVM 目录正确返回 False。
- `engine.py` 慢查询日志 `.format(count=5)` 输出 `慢查询深度分析完成，采集到 5 条 Top SQL`，无字面量残留。

## v26.11.14.0 (2026-11-14)

### 生日彩蛋（每年 11 月生日月专属）

- 首页版本徽章（`#version-badge`）在**每年 11 月**自动切换为生日庆祝样式：彩虹渐变流光 + 轻微跳动 + 🎂 摇摆；进入首页触发全屏 canvas 礼花（纯前端零依赖、约 8s 自动停止、可关闭）与可关闭顶部横幅「🎉 生日快乐！RaccoonX <当前版本号> 🎂」。
- 纯前端实现，不改后端、不落库、不影响巡检；亮/暗主题均可见；礼花层 `pointer-events:none` 不挡操作。

### 版本号

- 由 v26.11.13.1 提升至 v26.11.14.0（`modules/config/version.py` 单一出口，动态展示处自动跟随）。

## v26.11.13.1 (2026-11-13)

### 新增 Linux aarch64 二进制包（鲲鹏 920 / 飞腾）

- **先试跑再并入**：新增独立 `workflow_dispatch` 试跑通道 `try-linux-arm64.yml`（不挂 Release），在 GitHub 原生 arm64 runner `ubuntu-24.04-arm` 中跑 `quay.io/pypa/manylinux_2_28_aarch64` 容器。试跑 run `43355009624` 全绿，日志实测 PyInstaller bootloader `Linux-64bit-arm`（x86_64 为 `Linux-64bit-intel`）、产物 `RaccoonX-Linux-aarch64-*.tar.gz`，确认 EL8 aarch64 软件源能装齐 Python 3.11 共享解释器（`libpython3.11.so.1.0`）、JDK 11 与 unixODBC，无需 QEMU。
- `build/build_linux.sh` 的 `RELEASE_NAME` 由硬编码 `x86_64` 改为按容器 `uname -m` 生成（`amd64→x86_64`、`arm64→aarch64`），x86_64 产物名保持不变；`build-release.yml` 新增 `build-linux-arm64` job，并同步 `release.needs` 与资产收集，每次 tag 出 5 个客户端包。
- 中英 README、构建文档、Release 安装说明与官网下载中心改为双架构口径。边界不变：Oracle thick / GBase 原生驱动仍仅 x86_64，glibc 2.17 的旧系统仍走 Docker 多架构镜像。

### 修复：PyInstaller spec 把 pip 包名当成模块名（JPype1 → jpype）

- `JPype1` 是 PyPI 包名，Python 导入名是 `jpype`。`dbcheck_linux.spec` / `dbcheck_windows.spec` 的 `hiddenimports` 写成包名后，PyInstaller 打印 `ERROR: Hidden import 'JPype1' not found` 并**静默跳过该项**。本机 PyInstaller CLI 对照实验证实：该写法下 JPype 自带 hook 不触发，`org.jpype.jar` 与 `_jpype` 扩展都不进包；写成 `jpype` 后两者齐全且无报错。
- 已发行包未受影响（`modules/jdbc_connector.py` 等函数内的 `import jpype` 仍被静态扫描到，本地 `dist_verify` 副本里 jar / 扩展俱在），但 JDBC 插件是动态加载的，这条显式保险失效后一旦扫描路径变化就可能真缺件。
- 三个平台 spec 统一改为 `'jpype', 'jpype.imports'`；`dbcheck_macos.spec` 原先连 `jaydebeapi` / `jpype` 都未声明，一并补齐。`deploy/requirements*.txt` 里的 `JPype1>=1.5.0,<1.6` 是 pip 包名，属正确写法，保持不变。

### 新增：spec hiddenimports 防回归检查

- `scripts/check_spec_hiddenimports.py` 用纯标准库 AST 解析三个 spec，检查「包名 ≠ 导入名」误用与非法模块路径，并强制三个平台都显式声明 JDBC 后端；环境未装的传递依赖只 WARN 不阻断，`--strict` 可升级为失败。已接入 `Tests` workflow 的 `Verify PyInstaller hiddenimports` step，每次 push / PR 自动运行。

### 验证

- 三步验证：`compileall -q modules web_templates scripts` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 防回归检查正例通过；注入负例（把 spec 写回 `JPype1`、删掉 `jpype` 声明）均按预期 FAIL。
- 6 个 workflow YAML 解析通过，容器内 shell 片段 `bash -n` 通过；`gen_release_append.py v26.11.13.1` 输出含本段更新说明。

## v26.11.13.0 (2026-11-13)

### 恢复 Linux x86_64 二进制包出包（兼容麒麟 V10 SP3）

- **背景**：`build-release.yml` 的 `build-linux` 自 2026-09-04（`0dd0827`）起被 `if: false` 屏蔽，Release 只出 Windows / macOS 包；`rebuild-linux.yml` 与旧 `docker.yml` 同样被屏蔽，每次 tag 都多出 skipped job。Docker 多架构镜像（`docker-multiarch.yml`）自 `d3cf0f3` 起一直正常构建，与二进制包是两条独立链路。
- **根因（两条，此前只处理了第一条）**：① `manylinux2014`（CentOS 7 / glibc 2.17）基座过老，Python 3.11 下 Pillow / numpy / pandas / JPype1 命中不了预编译 wheel，退回源码编译又缺 jpeg / JDK 11 / libpython，2026-09-04 一天内十余次 `Build in manylinux2014 container` 失败后被屏蔽；② `DBCHECK_CI_LENIENT=1` 是 workflow 顶层 env，**不会自动传入 `docker run` 容器**，`build_linux.sh` 在容器内实际走的是 `pip install -r deploy/requirements.txt` 整条硬失败分支，而 Windows / macOS 走 `ci_install_deps.py` 宽松安装 + 离线 wheel——这是反复补 yum 依赖仍失败的主因。
- **修复**：`build-release.yml` / `rebuild-linux.yml` 的 Linux job 改用 `quay.io/pypa/manylinux_2_28_x86_64`（glibc 2.28），`yum` 一大堆 devel 包收敛为 `dnf` 必需组（JDK 11 + 基础编译链）+ 可选图像库兜底；显式 `-e DBCHECK_CI_LENIENT=1` 传入容器；补 `LD_LIBRARY_PATH` 让 PyInstaller 找到 `libpython`。产物 `RaccoonX-Linux-x86_64-<版本>.tar.gz` 兼容 glibc ≥ 2.28 的 x86_64 系统（RHEL 8 / 银河麒麟 V10 SP3 / 统信 UOS 等）。
- **恢复 Release 挂载**：`release.needs` 加回 `build-linux`、`Collect release assets` 加回 `artifacts/linux/*.tar.gz`；`build-release.yml` 的兜底安装说明与 `scripts/gen_release_append.py` 的「Linux 客户端暂未发布」文案一并更正。
- **清理（P1）**：删除与 `docker-multiarch.yml` 镜像名 / 平台完全重叠、且自带一套重复 Release 逻辑的旧单架构 `docker.yml`；去掉 3 处 `if: false` 及「临时屏蔽」注释。`build/build_linux.sh`、`build/README.md`、中英 README 的麒麟部署说明同步；产物命名不变，CI glob 兼容。
- **已知边界**：二进制包仅 x86_64；arm64（鲲鹏 / 飞腾）麒麟与 glibc 2.17 的 CentOS 7 仍使用 Docker 多架构镜像。产物与构建机 glibc 绑定，勿在更高 glibc 的机器上本地打包后拷到麒麟运行。
- **首次 CI 验证与依赖修复**：tag `v26.11.13.0` 首次运行 `build-linux` 已真正启动（不再 skipped），但核心模块校验报 `pandas (ImportError)`——`deploy/requirements.txt` 的 `pandas>=1.3.0` 无上限，PyPI 最新 pandas 3.1.1 强制 `numpy>=2.0.2`，而项目 pin 了 `numpy>=1.26,<2`；`ci_install_deps.py` 逐个 `pip install` 时先装 pandas 把 numpy 顶到 2.x、再装 `numpy<2` 压回 1.26，最终 `import pandas` 失败（Windows / macOS 走离线 wheel 联合解析，未触发）。已给 pandas 加上限 `<3`；核心校验失败时改为输出异常详情与 numpy / pandas 实际版本；Release 追加说明改为幂等，避免 tag 重跑产生重复正文。
- **二次 CI 验证与解释器来源修复**：加上限后核心模块 28 项全通过（日志实测 `numpy=1.26.4 / pandas=2.3.3`），但 PyInstaller 随即报 `Python was built without a shared library` —— pypa/manylinux 的 CPython 是用 `--disable-shared` 编译的（`build-cpython.sh` 的 `CONFIGURE_ARGS`），镜像里没有 `libpython.so`，而 PyInstaller 在 Linux 上必须嵌入共享解释器，这不是 `LD_LIBRARY_PATH` 能绕过的。改为在同一 `manylinux_2_28` 容器内 `dnf install python3.11 python3.11-devel`，使用 EL8 系统 Python 3.11（shared build，`libpython3.11.so.1.0` 在 `/usr/lib64`）；容器与 glibc 2.28 基线不变，产物兼容性不变。`rebuild-linux.yml` 同步，容器内新增 `sysconfig` / libpython 诊断输出。
- **三次 CI 验证与 ODBC 运行时补齐**：系统 Python 3.11 生效后 PyInstaller 已能 `Using Python shared library: /usr/lib64/libpython3.11.so.1.0`，但在 Analysis 阶段由 `hook-pyodbc` 隔离导入 `pyodbc` 时抛 `ImportError: libodbc.so.2: cannot open shared object file`。EL8 的 `unixODBC` 运行时包提供该库，已加入两个 workflow 的 dnf 必需组（含 `unixODBC-devel`）；psycopg2 / lxml / cryptography / bcrypt / nacl 等 hook 均已通过，无需额外补库。

### 其它

- 首页吉祥物改为透明底 GIF 动画，三态改用 CSS 光晕表达（`98b2e0d`）；版本号 29 处引用点统一升至 `v26.11.13.0`（`afc4e1c`）。

## v26.11.11.0 (2026-11-11)

### 修复：监控大屏侧栏榜单结构性错配（issue #65）

- **根因**：`modules/monitor/screen_metrics.py` 中 QPS / 连接利用率 / 连接数 / 活跃会话 / 慢查询 / 复制延迟 / 锁等待 7 个 TopN 榜单都是「一个实例一条」，条数上限等于实例数，只有表空间是「实例 × 表空间」才可能凑到 10 条；再叠加侧栏 `.panel{flex:1}` 的固定份数分配（空面板照样占一份、宿主面板 `flex:3.2` 吃掉近一半），5 个实例时同一批名字被重复列 7 遍，有数据的图被压到约 100px，y 轴实例名与图例 / 刻度纵向叠字。issue #65 反馈的「复制延迟 / 锁等待 / 慢查询 右侧三部分显示不全」即由此产生。
- 改为**实例健康矩阵**：左右两栏 6 张 Top10 榜单收敛成一行一实例的矩阵（实例 / QPS / 连接% / 剩余% / 异常徽章），按「状态严重度 → 异常项数 → 连接利用率」置顶，点行复用详情下钻；右栏保留「表空间剩余最危」与「宿主资源」。矩阵按行数自适应高度，趋势图吃掉剩余空间。后端零改动，直接读 `overview.nodes`。
- 新增 7 个 `webui.screen_hm_*` 键，9 语言以末尾 `update()` 追加并注册到 `app.py` 的 `S` 字典；删除 `setBar` / `barOpt` / `fitCats` / `grad` / `.chart-lim` 与「N / 10」截断角标等死代码。

### 修复：宿主资源时序链路（折线停滞 / 空态常驻 / tooltip `aN:aN`）

- 后端新增 `_ts_to_epoch()`：`MetricsStore` 里 `ts` 是 `datetime.now().isoformat()` 文本，原 `_read_host_series` 的 `float()` 失败后原样透出，前端 `new Date(ts*1000)` 得到 Invalid Date → `('0'+NaN).slice(-2)` = `aN`，tooltip 标题显示 `aN:aN`。现在 ISO / epoch 数字统一成 epoch 秒、脏点丢弃，并在 `_read_host_metrics` 透出 `host_sample_ts`（采集快照真实时刻）。
- `mergeHostPoint` 原按「相邻帧 ts 差 < 25s」判同采样周期，而 `data.ts` 每次请求现算、首屏 2s / 稳态 15s 轮询，差值恒小于 25 → **永远只更新末点、从不追加**，折线停在首次回填的历史点上，只有手动刷新浏览器才重新拉到数据。改按 `host_sample_ts` 去重（重复帧保留末点原始 ts），并新增 60s 节流的兜底补拉 `needHostSeriesBackfill`，首次回填空或失败也能自动补上。
- 启动瞬间 `fetchHostSeries()` 用空 `lastNodes` 调 `renderHostList([])` 写入 `.host-empty`，之后有数据只 append 行、从不移除 → 「暂无宿主数据（采集器未运行…）」常驻。现在有数据时清理残留空态，回填时 `lastNodes` 为空不再渲染；四项皆空的不可用实例改显示「宿主资源不可用」。
- `hostTimeLabel()` 兼容 epoch 秒 / ISO 字符串 / 无效值（退化为序号），tooltip 改用 `pts[dataIndex]` 的时间；`renderSpark` 每轮 `resize()`。

### 修复：宿主不可用行吃满面板 + 数值溢出

- `.hrow{flex:1 0 auto}` 让采集不可用行（无折线）也平分面板；ECharts 在 `.hspark` 插固定 px 高度 div 又通过 `flex-basis:auto` 参与内容尺寸，`flex-shrink:0` 阻止回收 → 每轮 `refresh()` 把行越撑越高。改 `flex:1 1 0` 隔断自举；新增 `.hrow.hrow-na`（`flex:0 0 auto`、迷你折线 24px），不可用行压成紧凑单行，采集恢复自动切回。
- Load1 浮点尾数 `0.6000000000000001` 撑破 40px 数值列压到徽标：新增 `hostVal()`（`toPrecision(8)`）+ `.hval` 省略保护，`overflow:hidden` 只加在不可用行，避免裁掉可用行的 ECharts tooltip。

### 修复：QPS 趋势曲线不可见与画布被裁

- 「按实例」模式原把 4 条 series 塞进一根线性 y 轴 + `scale:true`；实测本机 DM-主库 24.9~63.4、Oracle-主库 0.8~13.1、ob-test / halodb 0.2~0.5 相差两个数量级，低量级线被压成贴底直线甚至裁出可视区 → 图例 4 项、只见 1 条线。改成单 ECharts 多 grid 小倍数，一行一实例、各自独立 y 轴；合计模式 y 轴固定 `min:0`、30~60 个 `HH:MM:SS` 抽样成约 6 个 `HH:MM`，`BASE_GRID.right` 48→16。
- **趋势面板可滚动**：`#c-trend` 容器只有 325px、ECharts `getHeight()` 却是 737（左栏矩阵按行数自适应改变容器尺寸，但 ECharts 只在 init / window-resize 时读高度），画布下半部分含 x 轴被 `.panel{overflow:hidden}` 裁掉；按实例 `maxRows=floor(boxH/36)` 又直接截断实例、只给 `+N` 角标且无法滚动。现在加 `.trend-viewport`（`overflow-y:auto`）+ `setTrendCanvasHeight()` 显式画布高度，`chart(id)` 对已有实例校验 `getHeight()!==el.clientHeight` 自动 `resize()`；按实例全部画出、grid / title 改 px 绝对定位，行高 `clamp(50,(视口−18)/实例数,160)` —— 实例少时铺满，几十个实例固定 50px/行滚动查看；加载层改挂 `.panel`，滚动条加亮。

### 已知边界

- `web_templates/monitor_screen.html` 是 Jinja 模板，热重载即可见；但 `modules/monitor/screen_metrics.py`、`modules/web/app.py` 与 `i18n/*.py` 是 Python 模块，**必须重启 Web 服务**才生效；PyInstaller 打包版需重新出包。
- 中间栏「实例状态矩阵」在实例少时下方仍有空白，属原有视图设计，本次未纳入范围。
- 宿主迷你折线依赖 `MetricsCollector` 快照；采集器未运行或异地实例未配 SSH 时仍显示「宿主资源不可用」，属预期。

### 验证

- 三步验证：`compileall -q modules web_templates i18n` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 内联 JS `node --check`、CSS 括号平衡、Jinja `StrictUndefined` 严格渲染通过；9 语言键集合 zh=3461，ja / ko / es / fr / de / ru 各 3461 且 0 缺失，en=3469，zh_tw 仍只缺 61 个历史键。
- 宿主链路：后端 mock store 验证 ISO→epoch / 脏点丢弃 / `host_sample_ts` 透出；headless Chrome 18/18 断言 PASS（空态清除、无 `aN`、tooltip `17:39`、同采样不增点 / 新采样 +1、兜底补拉回填 20 点）。
- 宿主行高：复刻「1 不可用 + 4 可用」1920×1080 / 1920×908 各 17/17 PASS，不可用行 49px、可用行 146px / 103px，连续 3 轮 `refresh()` 高度零增长。
- 趋势：4 视口（1920×1080 / 908 / 768 / 720）× 2 模式 × 7 项断言全 PASS；30 实例按实例 30 grids / 30 titles / 30 series、画布 1518px 可滚动；最终回归 14/14 PASS；真实 4 实例铺满不滚动。

## v26.11.10.0 (2026-11-10)

### 新增：作者手记与捐赠者名单

- 新增「作者手记」页（原「支持作者」捐赠页）：菜单、标题、关于弹窗按钮统一改为中性命名，删掉全部扫码邀请、免责安抚、金额暗示与成本铺垫；正文只保留感谢信、我的故事与参与方式，Apache 2.0 / 永久免费 / 无功能锁的合规口径改为陈述式说明。
- 微信 / 支付宝双收款码切换，选择记忆到 localStorage；收款码从常驻卡片改为右栏目录卡下方的折叠入口（✦ +「留了张小卡片 / 点开看看」），默认收起，展开时自动取消侧栏 sticky 以适配矮屏，展开后双码、收款方与识别说明完整可扫。
- 新增捐赠者名单：以 README「社区支持者」15 人为出厂快照 `assets/web/donors.json`；新增 `/api/donors`，三层数据源＝手动覆盖 `data/donors.json`（`enabled:false` 可关）> 官网缓存 `data/donors_cache.json` > 随包出厂快照。后台 daemon 每 30 分钟拉 `https://dbcheck.top/donors.json`，8s 超时、tmp + `os.replace` 原子写、失败保留旧缓存，离线也能显示。
- 名单改为**心形文字云**常驻在右栏折叠入口上方：中心「感谢您的支持」24px 渐变大字，15 个名字 12.5–18.5px 错落排布（三档配色、轻微旋转与位移、一处淡色竖排），配淡心形轮廓与散落爱心；只显示名字，无日期 / 编号 / 金额 / 总数 / 按钮，附一行退出通道。

### 修复：九语言文案统一与折叠版式自洽

- 根因：`i18n/*.py` 里 donate 文案并存两套（主字典仍是旧「支持作者 / 扫一扫旁边的收款码」，末尾 `update()` 块才覆盖成「作者手记」）。Jinja 模板按 mtime 热重载、Python 模块进程内不重载 → 用户看到「新折叠布局 + 旧文案」。本次把 9 语言各 78 处 donate 定义统一为同一份最终值，彻底消除影子旧文案。
- 收款码折叠后，正文不再出现「旁边 / 一旁 / 扫一扫 / 点开」等位置与动作指代；个人收款的合规说明移入折叠卡底部 `donate_qr_disclaimer`，只在读者展开后可见。
- 9 语言补齐 `donate_cloud_core` 等新键，HTML 内写死的中文默认文本同步，避免 i18n 未加载时露出旧句。远程名单按不可信输入处理：后端只收字符串、去控制字符、单名 ≤24 字、总数 ≤500、去重保序；前端一律 `createElement + textContent`，不拼 innerHTML。

### 已知边界

- 官网 `donors.json` 需随本次发版推送到双仓；未推送前远程拉取返回 404，按设计降级显示随包的 15 人出厂快照。
- 本次改动包含 `i18n/*.py`、`modules/web/app.py`、`modules/core/paths.py` 等 Python 模块，**必须重启 Web 服务**才生效（Ctrl+F5 只刷模板）；PyInstaller 打包版需重新出包。
- 名单为「只记名」的鸣谢，不含金额与排序；不希望显示名字可通过 issue 退出。

### 验证

- 三步验证：`compileall -q` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 9 语言 donate 引用键与新键 0 缺失、52 个 donate 值 × 9 语言禁词命中 0；各语言 78 处 donate 定义值全等于最终值。
- 主模板 22 个 script 块 `node --check` 0 失败、14 个 style 块括号平衡；Jinja 完整渲染 1,587,957 B。
- `/api/donors` 四态实测：`bundled 15` → `cache` → `override` → `enabled:false`；清洗函数 8 类异常输入通过；Chrome 用真实 `loadDonors()` 注入 XSS payload → `CHIPS=3 IMGTAG=0`，恶意串未变成元素。
- headless Chrome 浅色首屏 / 云区放大 / 展开态 / 深色主题 4 张截图均无溢出、遮挡或错位。

## v26.11.9.1 (2026-11-09)

### 新增：AI 聊天助手接入 BIC-QA 知识库

- 右侧 AI 面板输入框下方新增「引擎」切换：**配置的 AI 模型**（默认，原 `/api/chat/stream` SSE 链路一字未改）/ **BIC-QA 知识库**（走既有 `/api/bicqa/ask`，复用四段式渲染）。发送逻辑在取页面上下文之后、SSE 之前分叉，BIC-QA 不进入巡检意图识别。
- BIC-QA 请求携带 `dbtype`（优先当前页面数据源类型，回落配置默认库型）与 `mask`（遵循 `enable_masking` 脱敏开关）；切换时预加载 `/api/bicqa/config`，未配置 Key 时状态栏可直达配置页。
- 官方桥接每次提问新建会话，前端把最近 2 轮问答拼进问题作为上下文，最多保留 6 轮，清空对话一并重置。引擎选择持久化到 localStorage，请求中禁用切换防止串话，标题栏显示「BIC-QA 模式」徽标，中英文案同步（新增 11 个 i18n 键）。
- 边界：`/api/bicqa/ask` 只校验 API Key、不校验 `bicqa.enabled`，前端仅提示不拦截；本次未改后端接口。

### 新增：近一年巡检日历（按当日最差评分着色）

- 首页新增 GitHub 贡献图式 **53 周 × 7 天** 热力图：灰色=未巡检，≥90 深绿 / ≥75 中绿 / ≥60 浅绿 / ≥45 橙 / <45 红；图例写明「按当日最差健康评分着色」，避免被误读成 GitHub 的「深绿=次数多」。
- 新增 `GET /api/home/inspection_calendar?days=365`（30~366），按日聚合次数 / 最差分 / 平均分 / 异常数 / 最差实例；前端补灰格、月份与星期标签、hover 明细、空态引导，灰格用 `var(--border)` 跟随深浅主题。`instance_manager.py` 给 `inspect_time` 加 `IF NOT EXISTS` 索引，老库启动自动补齐。
- 修复边界：后端把查询窗口起点对齐到周日、前端直接用 `since` 铺满 371 格，否则网格最左一列「有巡检却显示灰」且今天落在网格外。

### 改进：首屏统计口径统一与布局整合

- `累计巡检次数` 与按库型分布从 `data/history.db::snapshots` 改为评分历史 `pro_history.db::inspection_history`（与日历同源，按 `normalize_db_type()` 归一，评分历史库缺失时回退旧口径）。本机实测 **396 次 = 按库型 20 类求和 = 日历 396 次 / 56 天有巡检**，三处数字不再打架。
- 六项统计先收成欢迎卡片内一行小条，再按反馈移入巡检日历卡片右侧，改为 **3 列 × 2 行** 彩色描边小卡（配色呼应热力图色阶、竖分隔线、hover 反馈）；欢迎卡片恢复横向布局。≥1320px 保持两栏，窄屏自动堆叠 / 折列。
- 6 个 `hero-stat-*` id 与 `data-i18n` 全部保留，`loadHomeStats()` 的数字滚动无需改动；新增 17 个 `webui.home_cal_*` 键（中英同步），其它语言缺键时保留中文原文，不显示 undefined。

### 已知边界

- 评分历史表 `instance_id` 是 `md5(db_type-host-port)`，与实例表主键不同源且无 owner/scope，按可见实例过滤会误杀全部记录；新接口沿用首页既有的**本机全局聚合**口径，多租户隔离仍是独立待办，本次未扩大改造范围。
- 热力图格子暂只做 hover，不支持点击跳转：`/api/pro/history?limit=20` 尚无 `date=` 参数。
- 前 6 个月全灰是真实数据（本机巡检历史从 2026-05-07 开始），不是渲染故障。

### 验证

- 三步验证：`compileall -q` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 主模板 22 个 script 块（约 89 万字符）`node --check` 全通过；CSS 花括号 892/892 平衡；23 个首页 i18n 键中英齐全、DOM 无重复 id。
- BIC-QA 聊天 mock DOM 19/19 + 分叉 2/2 PASS；热力图真实数据 18/18 PASS；两栏布局结构 22/22 PASS、渲染复跑 6/6 PASS。
- 接口实测 `inspection_total=396`、`source=score_history`、`inspection_by_db` 20 类求和 396、`active_days=56`、`since=2025-11-09` / `until=2026-11-09`。

## v26.11.9.0 (2026-11-09)

### 修复：首页统计口径混乱（规则数 149 → 839）

- 现象（用户反馈）：首页「规则数」显示 149，怀疑不是实时取值。核查后确认六个首屏数字**全部实时查库、无缓存**（仅页面停留期间不轮询），但规则数确实错。
- 根因一（后端）：`/api/home_stats` 用一段**写死的 13 个库型别名**调 `list_rules(db_type=...)` 统计，精确字符串匹配且不做归一化，只命中 11 种，漏掉 oceanbase / mongodb / db2 / clickhouse / gbase / hgdb / vastbase / uxdb / redis / tdsqlc_mysql 等 13 种。
- 根因二（前端）：把 `rule_engine_by_db`（「库型×规则」分布，一条规则可适用多库型）**求和当总数**，既漏库型又重复计数；后端其实一直返回了正确的 `rule_engine_total=375`，只是三段 if/else 永远优先走到 by_db 分支。
- 修复（`modules/web/app.py`）：规则分布改为**动态枚举规则自身声明的 `db_types`** + `driver_registry.normalize_db_type()` 归一（`_jdbc` 去后缀、`hgdb`→`highgo`），同条规则内别名去重；by_db 从 11 种恢复到 **22 种**，并注明不可求和当总数。
- 口径统一：新增 `inspection_query_total`，实时 `SELECT COUNT(*) FROM inspection_query`（本机 **839**），首屏「巡检规则」取该值，与官网「839+ 巡检规则」同口径；健康驾驶舱「规则统计」卡保留 `rule_engine_total`（**375** 条 YAML 告警规则）并改副标题区分。i18n 中英同步、老接口无新字段时逐级回退。
- 三套口径从此分明确认，互不相加：**839** = 模板巡检项（`inspection_query`）；**375** = 规则引擎告警规则（builtin YAML）；**267** = 基线配置项（`inspection_baseline`）。

### 改进：菜单精简 P0 / P1（只收敛导航，不删能力）

- P1 菜单配置化：`web_templates/index.html` 新增 `MENU_MERGE_GROUPS`，把历史 5 / 巡检配置 4 / 知识库 3 / 实时监控 2 共 14 个页面收成 **4 个一级入口**，内容区顶部出 Tab 条切换，一级菜单 43 → 33；后端 340 个 API、所有 page 容器、seed 42 项菜单**一个没删**，改一处配置即可整体回退。RBAC 不削弱：组内非 lead 隐藏，lead 可见性 = 组内任一成员有权限。
- BIC-QA 保持独立一级菜单：它含对话 / 告警分析 / AWR 分析 / 配置四个子功能，与 RAG / doc-kb / schema-dict 的事实库维护不是同类，且跨分组、高频，不予折叠。
- 顺带修 3 个真 bug：`showPage()` 的 `titles` 补 `workflow` / `workflow-task` / `twin`（原来顶栏显示原始英文 code）；`bicqa` 改由 `showPage` 统一派发并消除两处重复 `loadBicqaPage()`；删除 `loadUmAdminPage()` 未定义调用。
- P0 清理：删 `scripts/inspection_api.py`（1114 行 / 21 路由、无 import 无注册）、DEPRECATED `_get_gbase_driver()`；`modules/skill/` 经复核是**对外发布的 SkillHub 技能包**（不是死代码），保留源码，仅从 3 个 PyInstaller spec 的 hiddenimports 移除，发行包少 9.1MB。

### 新增：MCP 三个写类工具接上 WriteGate（读自动 / 写审批 / 全审计）

- `kill_session` / `apply_index` / `execute_sql` 补上独立 handler，`HANDLERS` 9 → **12**；`dispatch_skill` 统一从 HANDLERS 路由，读写共用一套实现。
- 闸门顺序：`assert_visible` → 解析 db_type → `WriteGate.propose` → 返回 `APPROVAL_REQUIRED` + 任务号；命中阻断规则返回 `BLOCKED_BY_RULE`（连审批队列都不进）；审计写 `mcp.<op>`。
- 安全红线：**MCP 客户端不能自审批**，`approver` 只认进程内受信调用方的形参，`arguments` 里塞的 `approver` / `principal` 一律丢弃。
- README 中英补 3 个写类工具行，把过时的「写操作不走 MCP」改为「写操作绝不在 MCP 侧直接执行」。

### 修复：CI 出包缺 macOS arm64 资产

- 现象：v26.11.9.0 首次 tag 触发的 `Build Release Binaries` 显示 `cancelled`，Release 只有 Windows + macOS x86_64 两个资产，缺 `RaccoonX-macOS-arm64-*.tar.gz`；两次触发都复现，非偶发。
- 根因：`Build macOS (arm64)` job 用 `runs-on: macos-14`，而 GitHub 已于 **2026-11-02 退役 macOS 14 runner image**（含 `macos-14` / `-large` / `-xlarge` 标签）。job 在 `runner_id=0`、0 个 step 的情况下 1 秒内被取消，属 runner 池不可用；`fail-fast:false` 让另外两个 job 与 `Attach to Release` 照常成功，于是静默少包。v26.11.5.1（11-05）还能跑通是退役过渡期的残留容量。
- 修复（`.github/workflows/build-release.yml`）：arm64 runner 改固定为 **`macos-15`**（官方推荐 arm64 标签，与 x86_64 的 `macos-15-intel` 同代），不采用会漂移的 `macos-latest`；全仓仅此一处 `macos-14`。
- 发版流程补充：本机无 `gh` / `GITHUB_TOKEN`、HTTPS 凭据也不可用 → 无法调 API rerun 或 workflow_dispatch；重触发只能 `git tag -f -a <tag>` + `git push -f origin <tag>`（tag 对象更新会重新触发 `on.push.tags`，Release 不删、下载 URL 不变、`allowUpdates:true` 重传资产）。

### 其它

- 官网双仓「836+ 巡检规则」→ **839+**（index.html 5 处，口径为 `inspection_query` 表实数）。
- 版本号统一升至 `v26.11.9.0`（29 处引用点：`modules/config/version.py` 与 `version.json`、skill 脚本、4 个 CI workflow、`deploy/Dockerfile` 与 compose、`build/`、`scripts/`、`assets/web/static/js/login.js`、登录页、README 中英徽标）；批量替换时保留描述历史事件与存量库边界的 `v26.11.5.1` / `v26.11.5.0` 注释。

### 验证

- 三步验证：`compileall` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12。
- 相关单测 8 个文件 **69 passed**；3 个 PyInstaller spec `ast.parse` OK 且无 `modules.skill`。
- 首页统计接口实测：`inspection_query_total=839` / `rule_engine_total=375` / `baseline_total=267` / `rule_engine_by_db` 22 种；前端两处取数模拟分别得 839 与 375，老接口回退路径正确。
- 菜单合并 mock DOM 断言 21/21 PASS；源模板 22 个 script 块（约 88 万字符）剥离 Jinja 标记后 `node --check` OK。
- `tests/refactor_paths_test.py` 的 2 个失败经恢复 HEAD 版复跑确认为**既有基线问题**（旧路径硬编码扫描 / dry-run 环境状态），与本版改动无关。

## v26.11.5.1 (2026-11-05)

### 修复：模板章节号与报告不一致（OceanBase 独有）

- 现象（用户反馈）：OceanBase 巡检报告里「日志盘容量」显示为**第 18 章**，而模板管理页是**第 22 章**，怀疑巡检没按模板执行。
- 根因：报告渲染会把**空章节剔除后连续重排章节号**（`inspection_engine` 的 `if not queries: continue` + 重排 1..N，注释原话「报告中章节序号必须连续」）。OceanBase 模板继承自 MySQL 骨架，当年只删了查询、留下 4 个章节壳，其查询数均为 0：
  - 第 4 章 性能分析（OB 无对应状态变量）
  - 第 7 章 复制状态检查（OB 分布式无主从）
  - 第 13 章 索引使用情况（OB 不支持 performance_schema）
  - 第 14 章 主从复制延迟（OB 无主从）
  - 于是模板 22 章 → 报告 18 章。**其余 22 种库型的模板均无空章节，编号天然一致**，故只有 OB 暴露此问题。
- 修复（`init_db.py`）：内置 OB 模板**删除这 4 个空壳章节并重排为 1..17**，日志盘容量固定为**第 18 章**，模板与报告逐章对齐。
- 存量库迁移（`dal.py::ensure_oceanbase_no_empty_chapters`，启动时自动执行）：
  - 只删「**查询数为 0 且标题命中 `OCEANBASE_PRUNABLE_CHAPTER_TITLES` 白名单**」的章节，**用户自建的空章节一律不动**。
  - 章节号重排用**两阶段更新**（先全部挪到临时号段再写回），避开 `UNIQUE(template_id, chapter_number)` 约束冲突。
  - 覆盖该库型下所有 OB 模板（含用户复制的副本），幂等，失败仅告警不影响启动。
  - 调用顺序排在日志盘章节补齐（`ensure_oceanbase_log_disk_chapter`）之前，保证新章落到第 18 章。

### 修复：模板页查询显示占位 SQL

- 现象（用户反馈）：模板管理页里日志盘三个查询全是 `SELECT 'N/A' AS note FROM DUAL WHERE 1=0`（实测数据本身是真实采集的，只是模板页 SQL 与执行的 SQL 不一致）。
- 根因：v26.11.5.0 初版为集中处理 OB 版本差异，把真实 SQL 只放在采集钩子里，模板章节里播种的是占位符。
- 修复：模板章节改存**真实 SQL**（模板页所见即实际执行）；采集钩子改为**条件注入**——仅当该 key 缺失（老库未迁移）或仍是旧占位 SQL 时注入，**用户在 UI 改过的 SQL 以用户为准、不再覆盖**。
- 存量库迁移：`ensure_oceanbase_log_disk_chapter` 增加占位迁移，把仍是占位的行**逐 key 原位更新**为真实 SQL，用户改过的不动，且不重复插入章节。

### 验证

- `scripts/verify_oceanbase_log_disk.py` 扩至 **87 项断言**，全通过：模板无空章节、章节号连续 1..N、日志盘=末章（18）、老库 22→18 迁移、二次调用幂等、**用户自建空章节被保留**、章节存真实 SQL、钩子兜底注入、占位迁移幂等且不覆盖用户修改。
- 三步验证：`compileall` EXIT=0；`import modules.web.app` OK；`discover_plugins()` = 12；OB 规则 16 条（含 `ob_log_disk` 4 条）。
- 本机 `data/inspection.db` 实况：18 章、编号连续、0 空章节、末章为日志盘容量。

## v26.11.5.0 (2026-11-05)

### 新增：OceanBase 日志盘（Clog）容量巡检（含 sys 租户写入拒绝预警）
- 来源：用户实测故障 —— 租户 `sys` 的日志盘用量超过 95% 后 OceanBase **直接拒绝写入**，事务无法提交、业务报错回滚，属「服务已不可用」级故障，问能否巡检出来。
- 排查结论：**此前完全巡检不出来**。全仓库无 `log_disk` / `LOG_DISK` / `clog` 任何代码；`oceanbase.yaml` 原有 12 条规则（连接数×2 / 长查询 / 慢日志 / binlog / sql_mode / buffer pool / Primary Zone / Locality / Unit 不均衡 / 合并参数 / 副本数）无一条涉及日志盘；`main_oceanbase.py::_customize_queries` 里 `ob_unit_info`（`DBA_OB_UNITS`）与 `ob_server_stat`（`GV$OB_SERVERS`）被降级为空查询占位 —— 理由是「仅 sys 可见，业务租户查会报 Table doesn't exist」，于是连 unit 的 `LOG_DISK_SIZE` / `LOG_DISK_IN_USE` 都没采过，规则层无从判断。
- 采集层（`main_oceanbase.py` 新增 G 段，3 个 context 键）：
  - `ob_log_disk`：`GV$OB_UNITS` 逐租户逐节点取 `LOG_DISK_IN_USE` / `LOG_DISK_SIZE` 与计算列 `USED_PCT`，**按 USED_PCT 倒序**，`WHERE LOG_DISK_SIZE > 0` 提前滤掉分母为 0 的行（否则 `USED_PCT` 为 NULL 会让整条判定失效）。
  - `ob_log_disk_limit`：`SHOW PARAMETERS LIKE 'log_disk_utilization_limit_threshold'`（写入拒绝阈值，默认 95）。
  - `ob_log_disk_recycle`：`SHOW PARAMETERS LIKE 'log_disk_utilization_threshold'`（日志回收水位，默认 80）。
  - **视图选 `GV$OB_UNITS` 而非 `DBA_OB_UNITS`**：前者自 V4.0.0 提供，当前租户可查自身、sys 租户可查全集群；后者仅 sys 可见（正是原先那条降级注释的坑）。故用普通业务租户连接即可采到本租户日志盘，不必强制 sys 账号。
- 规则层（`oceanbase.yaml` 新增 4 条，OB 规则 12 → 16）：

  | 规则 | 判据 | 级别 | 含义 |
  |---|---|---|---|
  | `ob_log_disk_limit_reached` | `USED_PCT ≥ 实例实际 limit 阈值` | high | 该租户**写入已被拒绝**，事务无法提交 |
  | `ob_log_disk_above_recycle` | `recycle ≤ USED_PCT < limit` | medium | 超过回收水位、clog 回收跟不上，继续增长即拒绝写入 |
  | `ob_log_disk_limit_relaxed` | limit 阈值被上调至 > 95 | medium | 写入刹车被人为放松，实际压力可能已很高 |
  | `ob_log_disk_unavailable` | 未采到 `GV$OB_UNITS` 数据 | info | 明确告知「**不是没问题**」，避免巡检静默通过造成错觉 |

- 三个必须守住的口径（写进规则注释，防后人改错）：
  - **阈值读实例真实参数、不硬编码 95** —— 官方应急手段就是临时上调 `log_disk_utilization_limit_threshold`，运维改过之后仍按 95 判定会误报、也会掩盖真的复发；
  - **分母是 `LOG_DISK_SIZE`**（clog 预分配 + 循环复用），与 `df` 的物理磁盘使用率不是一回事，用物理盘做分母会既误报又漏报；
  - **clog 是 per-node 的，任一副本超限即报，绝不取平均**（取平均会漏掉真正危险的那份）。
- 报告层新增第 22 章「日志盘容量（Clog）」（3 个 query_key）。章节内 SQL 为占位、真实 SQL 由采集钩子注入：章节渲染按 `query_key` 建表头（没有 key 就没有表格），而 OB 版本差异（3.x 无 `GV$OB_UNITS`）集中在采集层处理，两处各写一份必然走样。
- **存量库补齐**（最容易漏的一环）：`init_default_templates` 对已存在的默认模板整体跳过，新增章节**永远进不了老库**。新增 `dal.ensure_oceanbase_log_disk_chapter()` 幂等挂在 `_ensure_tables` 里：模板内已有任一目标 query_key 即视为已补齐（用户可能手工建过同名查询），章节号优先用 22、被占用则顺延到「当前最大章节号 + 1」，**绝不覆盖、绝不删除用户已有章节**，异常只告警不阻断启动。
- 验证：`scripts/verify_oceanbase_log_disk.py` **60 项断言全通过**，覆盖六个场景 —— 96.5%@95 报写入拒绝（消息含真实数值与租户号、无占位符残留）；85%@95 只报回收水位；**96%@98 不误报写入拒绝、改报「阈值被放宽」**；单副本 97% 其余 10% 仍报（证明不取平均）；参数查询为空时回退默认 95 仍能判定；空数据 → info 提示且不误报；另含第 22 章定义完整性与存量库幂等补齐（首次返回 3、再次返回 0、章节号正确）。

### 修复：规则引擎 `_SafeContext` 迭代导致巡检进程死循环
- 现象：`rule_engine._SafeContext` 只实现 `__getitem__`，Python 会退化为旧式迭代协议 —— 不断请求 `__getitem__(0)`、`__getitem__(1)`……直到抛 `IndexError` 才停；而该类的 `__getitem__` 越界时**返回 `None` 而不是抛 `IndexError`**，于是迭代永不终止。YAML 规则里只要写一句 `[p for p in context.xxx]` 就能把巡检进程挂死。
- 修复：显式实现 `__iter__` —— dict 迭代 key、list 迭代元素、其余返回空迭代器（与 `_wrap` 只包装 dict/list 的约定一致）。

### 已知缺陷（本次未修，已规避）
- `rule_engine._safe_eval` 把解析后的 params 放进 `eval` 的 **locals**，而生成式表达式（genexp / 列表推导）在 CPython 中是独立作用域、只能看到 **globals**：`any(... for u in units)` 会抛 `NameError`，被吞成 `(False, err)` —— **规则永不触发且无任何报错**。
- 波及全仓 **71 条**带推导式的内置规则（dm / mariadb / hgdb / kingbase / haloDB / mongodb 的磁盘用量规则，以及 OceanBase 原有的 `ob_unit_imbalance` / `ob_merge_trigger` / `ob_replica_low` —— 难怪这三条从来报不出来）。
- 本次**没有**顺手修：改一行（params 并入 globals）会一次性复活 71 条规则，且其中 `ob_unit_imbalance` 的判据本身有问题（多 Zone 就触发，必误报），误报风险需单独评估。因此本次 4 条新规则刻意只用「标量 + SQL 已倒序的第 0 行」判定，YAML 里已写明原因与复发风险。

### 其它
- 版本号统一升至 `v26.11.5.0`（28 处引用点，含 `modules/config/version.py` 与 `version.json`、skill 脚本、4 个 CI workflow、`deploy/Dockerfile` 与 compose、`build/`、`scripts/`、`assets/web/static/js/login.js`、登录页）。
- 使用边界：**业务租户只能看到本租户的日志盘**，要覆盖 sys 租户（其日志盘满会卡住全局元数据写入）需改用 sys 账号连接 —— 该提示已写入 `ob_log_disk_unavailable` 规则文案；OceanBase 3.x 无 `GV$OB_UNITS`，采集降级为 info 提示而非静默通过。

## v26.11.4.0 (2026-11-03)

### 修复（P0）：未配置 SSH 时，宿主资源指标「静默用中心机数据冒充目标机」
- 现象：数据源未开启 SSH 时，宿主资源（CPU / 内存 / Swap / Load1 / 磁盘 IO）展示的是**DBCheck 所在机器**的数据，没有任何提示；同机部署时正确，异地部署时会把中心机的资源水位当成远端数据库服务器的。
- 根因：`modules/pro/metrics_collector.py::_collect_host()` 的「未配置 SSH」分支**无条件**返回 `_collect_host_local()`，完全不判断数据库实例是否真在本机。已有的 `_is_self_host()` 只用在「配了 SSH 且远端采集失败」的回退分支，未覆盖此路径。同类历史问题：MariaDB 健康报告「C 盘警告误取自本地主机」。
- 修复：
  - 判断入参改用**数据库主机地址 `inst['host']`**（不是 `ssh_host`）——宿主采集与连库隧道共用同一套 SSH 凭据，但判定同机与否必须看数据库本身在哪台机器。
  - `_is_self_host()` 升级为本机身份集合判定：hostname / FQDN / hostname 解析 IP / **psutil 枚举的全部网卡 IP** / UDP 出口 IP，模块级 TTL 300s 缓存。多网卡机器上用户常填本机另一网卡的 IP，仅靠 hostname 解析会漏判成远程。另补齐 IPv6 方括号剥离、`127.0.0.0/8` 整段环回；空地址视为本机（本地文件库场景，如 SQLite）。
  - 判定结果：本机 → 本机采集并标注来源 `local`；非本机 → 返回 `unavailable` 并带明原因「未配置 SSH：实例主机 X 非本机，无法采集其宿主资源」，前端可悬浮查看，不再静默给错数。
  - `_collect_host_local()` 内部统一标注 `source='local'`（已有的 unavailable 不被覆盖），使「配了 SSH 但远端失败且 ssh_host 指向本机」的既有回退分支也自动带正确来源，口径一致。
  - 配套：`monitor_sentinel.py` 补 `src == 'local'` 分支（否则 AI 巡检上下文丢失来源说明）；`i18n/zh.py` / `en.py` 新增 `monitor.host_src_local`。
- 验证：20 项断言全通过 —— localhost / 127.0.0.53 / ::1 / [::1] / 空 / None → 本机；8.8.8.8、TEST-NET-1 地址、陌生主机名 → 非本机；**本机第二网卡 IP → 本机**（多网卡覆盖生效）；同机 → 来源 `local` 且带真实 `host_cpu`；异地 → `unavailable` + `host_error` 含原因与实例地址且**不含任何 host_ 指标**；SSH 指向非本机且失败时不回退本机；`host_error` 经 `save_snapshot` → `get_latest` 往返可回传前端。
- 已知边界（不改）：Docker 部署时 DBCheck 在容器内，实例 host 填 `127.0.0.1` 会被判为本机从而采容器指标，而真实数据库可能在宿主机——无法自动判定，靠来源徽标与文案提示用户自行判断。

### 新增：监控大屏接入「宿主资源」面板（小倍数折线）
- 背景：宿主采集能力早已具备（SSH 内联 psutil / eBPF，或 `/proc` 零依赖兜底，目标机零部署），但**监控大屏（`/monitor-screen`）此前完全没有宿主指标**——首页监控卡片有，大屏没有。
- 架构决策：大屏**不自行发起 SSH 采集**，改为复用常驻 `MetricsCollector` 的存储结果（`metrics_snapshot.payload` 中的 `host_*` 键）。理由：采集器在 Web 启动时即常驻、每 30s 一轮、覆盖全部实例，大屏只读即可——零额外 SSH 开销（不叠加连接压垮 sshd、不拖慢大屏 15s 采样轮），且与首页监控卡片、AI 巡检口径完全一致（同一套 P0 同机判定与来源标注）。
- 实现：
  - `modules/monitor/screen_metrics.py`：新增 `_read_host_metrics()`（当前值）与 `_read_host_series(iid, limit=60)`（历史序列）；`_commit_snap()` 注入 `snap['host_res']`；`_build_nodes()` 显式投影 `host_res`（该函数是白名单投影，漏加则前端拿不到）。
  - `modules/web/app.py`：新增 `GET /api/dashboard/host-series`（`limit` 默认 60、钳制 1–240，`ids` 逗号分隔可选）。**按需拉取，不参与 15s 常规轮询**，避免每轮解析大量历史 payload。
  - `web_templates/monitor_screen.html`：宿主面板采用小倍数（small multiples）——每个实例一行 = 当前值行（CPU% / 内存% / Swap% / Load1 / 来源徽标）+ 下方 46px 迷你折线，覆盖最近 30 分钟（60 点）。
- 折线图三处关键设计：
  - **双 Y 轴**：CPU% / 内存% / Swap% 是 0–100 百分比（左轴固定 0–100），Load1 是绝对值（右轴 `scale: true` 独立自适应）——量纲不同，单轴会把 Load1 压成贴底直线。
  - **DOM 按实例 ID 复用**：只更新文本/配色、不重建节点，否则每轮重建会导致每行 echarts 实例泄漏；已消失的实例行 `dispose` 后移除。
  - **`connectNulls: false`**：采样缺失保留 `null`，不伪造 0、不连成假线；`mergeHostPoint()` 以 25s 为同周期阈值去重（采集 30s / 轮询 15s，防重复点）。
- 历史序列的一个真实缺陷已修正：`get_recent(iid, n)` 原按 n 行**先裁剪再过滤**无效点，近期采集失败时有效点不足 n，30 分钟窗口会悄然缩水（SSH 中断 20 分钟 → 窗口只剩 10 分钟）。改为**多取一倍（上限 480 行）→ 过滤四项皆空点 → 取最近 n 个有效点**。
- 验证：后端时序 20 项、端点 23 项（含 limit 钳制 999→240 / `abc`→60 / 0→1、ids 空片段过滤、采集器未运行时 `ok=true` 且 series 为空）、前端 32 项（函数源码由脚本从 HTML 实时抽取、非手工复制）全通过；回归 P0 同机判定 20 项、大屏链路 16 项全通过；`py_compile` 6 文件、`node --check` 大屏全部 JS 通过；文案键 15 个「注册数 = 引用数」，中英零缺失。

### 优化：大屏右栏移除「实例健康分布」饼图，宿主面板加高
- 移除原因：顶部状态筛选芯片（全部 / 严重 / 警告 / 正常）已实时带各状态实例数，饼图属重复展示。
- 高度重算：右栏由 6 个面板变 5 个。原为 `5×1 + 2.2 = 7.2` 份，现取 `4×1 + 3.2` —— **总份数保持 7.2**，故其余 4 个常规图表（复制延迟 / 锁等待 / 慢查询 / 表空间）高度不变，腾出的空间全部给宿主面板（1080p 下约 275px → 约 400px，小倍数行由 3–4 行增至约 5 行，其余滚动）。
- 清理范围：模板结构、`panelHasData` 判定、加载层 id 数组、图表初始化数组、`refresh()` 内的统计与 `setOption` 整段，共 5 处，无残留引用。

### 其它
- 版本号统一升至 `v26.11.4.0`（25 处引用点，覆盖 `modules/config/version.py` 与 `version.json`、skill 脚本、4 个 CI workflow、`deploy/Dockerfile` 与 compose、`build/`、`scripts/`、`assets/web/static/js/login.js`、登录页）。
- 说明：历史回放模式下宿主面板显示「暂无宿主数据」属预期——历史库不存宿主指标；刚启动采样点 < 2 时显示「趋势序列积累中…（每 30 秒一个采样点）」，约 1–2 分钟后出线。

## v26.11.3.0 (2026-11-03)
- **修复：通知邮件中的报告链接为 localhost，其它电脑无法打开**
  - 根因：`modules/web/app.py::_remember_base_url`（before_request）**无条件**把每次浏览器请求的 `host_url` 记进 `app.config['REMEMBERED_BASE_URL']`，不过滤回环地址；且为「最近一次请求覆盖」，服务器本机一次 `http://localhost:5003` 访问即冲掉先前 LAN IP。后台定时巡检无请求上下文，`modules/web/scheduler.py::_report_base_url()` 优先级 2 直接取该值拼出 `http://localhost:5003/share/xxx`；优先级 3 的「自动探测 LAN IP」永远走不到。收件人在其它电脑打开时，localhost 指向的是收件人自己的机器。
  - 修复：
    - `modules/notify/__init__.py`：新增 `is_loopback_url()` 与 `resolve_report_base_url()` 统一决策函数（Web 路由与调度器共用一套判定）；自动探测排除回环地址，并沿用被拒回环地址中的真实端口（服务跑自定义端口时不再错写 5003）；`save_notifier_config` 支持 `report_base_url` 字段。
    - `modules/web/app.py`：`_remember_base_url` 源头过滤 localhost / 127.x / ::1；通知配置 API 透传 `report_base_url` 并返回 `report_base_url_effective`。
    - `modules/web/scheduler.py`：`_report_base_url()` 收敛为统一函数的薄封装。
    - `web_templates/index.html`：通知设置页新增「报告访问基址」卡片（输入框、保存、当前生效值展示、localhost 前置拦截）；`i18n/zh.py` / `en.py` 补 9 个键。
  - 链接基址优先级：**显式配置（Web UI 或环境变量 `REPORT_BASE_URL`）> 浏览器访问地址（回环一律丢弃）> 自动探测 LAN IP**。此前 `report_base_url` 无任何 Web UI 入口，只能手改 `dbc_config.json` 或设环境变量。
  - 验证：`is_loopback_url` 11 用例、基址优先级 6 用例、配置增量语义 3 用例全通过；Flask test_client 端到端 6 步（localhost 不被记住 → 生效 LAN IP、LAN IP 被记住、POST 保存、显式优先、邮件配置保存不清空基址、空串清空）全通过；`py_compile` / `node --check` 通过。全程 monkeypatch 拦掉落盘，未写真实 `dbc_config.json`。
  - 注意：Docker / 反向代理场景**必须显式配置**基址（自动探测会拿到容器内 172.17.x.x）；已发出的旧邮件中的 localhost 链接不会改变，仅新通知生效。
- 版本号统一升至 `v26.11.3.0`（19 处引用点）。

## v26.10.29.0 (2026-10-29)
- **修复：Docker 容器重启后 admin 密码被重置、自建账户被清空（Issue #68）**
  - 根因：`deploy/docker-entrypoint.sh` 每次容器 start 都执行 `python -m modules.user_management.seed`，而 `init_seed_data()` 开头的 `DELETE FROM um_user` 等 8 张表是**破坏性**的——每次重启都会清空用户表、用硬编码 `admin123` 覆盖 admin 密码、删除用户自建账户。与此前 #66/#67 不同，`um_rbac.db` 本就落在持久化卷 `/app/data/user_db/` 内（文件没丢），纯属 seed 逻辑把数据"自己抹掉"，不是卷未挂载。
  - 修复（`modules/user_management/seed.py`）：`init_seed_data()` 改为**幂等**——移除破坏性 `DELETE`，全部 `INSERT` 改为 `INSERT OR IGNORE`，依赖各表 UNIQUE 约束（`um_user.username` / `um_role.role_code` / `um_permission.perm_code` / `um_menu.menu_code` / `um_user_role(user_id,role_id)` / `um_role_menu_perm(role_id,menu_id)`）；菜单播种改用裸 `INSERT OR IGNORE`，避开 `menu_model.create` 的裸 INSERT 在二次运行时触发 UNIQUE 冲突。
  - 同步：`deploy/docker-entrypoint.sh` 注释固化幂等约定（警示勿加 reset/DELETE，避免复现 #68）；`deploy/docker-compose.yml` 修正误导性注释（`um_rbac.db` 在 `user_db` 而非 `pro_data`）。
  - 验证：独立脚本模拟「首次播种 → 改 admin 密码 + 建自建账户 + 删演示账户 → 再播种 ×2」，确认 admin 密码保留、自建账户保留、`role_menu_perm`/菜单/角色计数三次运行零增长、无重复授权。仅演示账户 `viewer` 删除后会被重新补种（旧版既有设计，admin/自定义账户不受影响）。
  - 说明：本次只改幂等性，**未改动默认口令**；首次安装仍会以 `admin / admin123` 创建默认管理员，建议部署后立即修改。

## v26.10.28.0 (2026-10-28)
- **修复：Docker 重建后用户自定义配置（通知/SMTP、AI、插件市场等）丢失（Issue #67）**
  - 根因：`dbc_config.json`（含通知邮件、AI、BIC-QA、插件市场等用户配置与 `.db_key` 引用）历史上位于 `PROJECT_ROOT`（程序根/镜像根）。Docker 下 `PROJECT_ROOT=/app` 不在挂载卷 `/app/data` 内 → 容器重建即丢，表现为"重启后通知邮件没了"。与打包版 #66 同类（frozen 下 `PROJECT_ROOT=_internal` 升级被覆盖）。
  - 修复（`modules/core/paths.py`）：新增 `DBC_CONFIG_PATH = DATA_DIR/"dbc_config.json"`（Docker 下落在卷内 `/app/data`，dev 下 `D:/DBCheck/data`）与 `DBC_CONFIG_PATH_LEGACY`，并在 `ensure_migrated()` 增加一次性迁移（旧存在且新不存在时移动，幂等）；统一替换 notify / i18n / web/app.py / inspection / intelligence / mcp_server / pluginkit / doc_kb / rag / oracle 等约 15 处读写点改用 `paths.DBC_CONFIG_PATH`。
  - **同类延伸：`mcp_server_config.json` 持久化（非敏感出厂默认）**：该文件是 git 跟踪的**非敏感出厂默认**（随仓库分发、不含密钥），与 `dbc_config.json`（运行期生成含密钥）策略不同——不做物理移动（会破坏 dev 仓库跟踪、使新克隆丢失出厂默认），改为读取时优先 `DATA_DIR` 用户自定义副本（持久化、卷内），缺失则回落仓库根出厂默认。
  - 验证：三步验证（compileall=0 / `import web_ui` OK / `discover_plugins` 计数=12，此前笔记记录的 11 已过时）通过；paths 模拟迁移幂等。

## v26.10.27.0 (2026-10-27)
- **修复：定时巡检「改配置不生效 / 禁用了还在跑」（Issue #65）**
  - 根因：APScheduler 3.x 的 job 主键参数是 `id=`，项目里写成了 `job_id=`。该参数被并入 `**trigger_args` 静默丢弃（trigger 已是对象时 `_create_trigger` 直接返回，trigger_args 根本不参与构造），于是**每个定时任务的真实 id 是一个随机 UUID**，连锁后果：
    - `get_job(业务 id)` 永远返回 None → `remove_job` 从不执行 → 旧任务残留、**改配置不生效、禁用后仍按旧时间触发、删除也删不掉调度器里的任务**；
    - `replace_existing=True` 因 id 每次都不同而退化成「新增」→ 调度器里同时存在多份同一任务（每天 9:00 与每周一 9:00 同时跑）；
    - `list_jobs` 的 `running` 状态永远为 False → 界面上所有定时任务都显示「已暂停」。
  - 修复（`modules/web/scheduler.py`）：`add_job` 改用 `id=job_id`，并加防御断言（注册后 `get_job(job_id)` 查不到即判定失败并记 error，不再静默失效）；新增 `_prune_orphan_jobs()` 清理历史遗留的随机 id 孤儿 job（不重启服务就升级时，旧 job 仍在内存里按老时间跑），执行时机在配置持久化之后（否则刚注册尚未落盘的任务会被误判为孤儿误删）。
  - 连带修复：v26.10.22.2 引入的「禁用=从调度器摘除」「中止即禁用」此前同样因 `remove_job` 失效而**从未真正生效**，本次一并恢复。
- **修复：定时巡检无「巡检人员」输入框，报告巡检人员恒为 Jack（Issue #65）**
  - 前端任务表单新增「巡检人员姓名」输入框（复用手动巡检已有的 i18n 键 `webui.inspector_name_label` / `placeholder_inspector` / `inspector_name_hint`，不新增键，繁体版缺失的 3 个键已补齐）；新建时预填当前登录用户，编辑时回填原值，提交时取表单值——移除 `saveJob` 两处分支里硬编码的 `inspector_name: 'Jack'`。
  - 后端默认值由硬编码 'Jack' 改为取当前登录会话用户（`display_name` / `username`），无登录态时回落 'DBCheck'。
- **新增：定时任务配置热加载（Issue #65）**
  - 背景：调度器内存里的 job（trigger + args）是注册时的快照，用户手工编辑 `data/scheduler_jobs.json` 后并不生效；而任务列表每次都实时读文件，界面显示的是新配置——出现「界面显示已改、实际仍按老时间跑」的不一致。
  - 三条生效路径：① 后台守护线程每 30 秒比对配置文件 mtime，变化即整体重载；② 任务触发前自检 mtime，保证「下次触发」使用文件里的最新配置（连接信息、巡检人员、通知开关）；③ 显式重载接口 `POST /api/scheduler/reload` 与界面「⟳ 重载配置」按钮。
  - 重载对齐三件事：文件内任务按最新配置重新注册、文件中 `enabled: false` 的从调度器摘除、文件中已删除的从调度器摘除；整体幂等。
- **验证**：新增 `scripts/verify_issue65_scheduler_job_id.py`（24 项断言）、`scripts/verify_issue65_hot_reload.py`（22 项断言）、`scripts/verify_issue65_api_e2e.py`（14 项断言，走真实 API 的进程内 test_client），全部 PASS。
- **修复：打包版升级后用户数据整体丢失（表现为「重启后密码被重置为初始密码」，Issue #66）**
  - 根因链：PyInstaller one-folder 把 `web_templates` / `db` / `modules` 收进 `<exe>/_internal/`，而 `paths._project_root()` 在 frozen 下选中的正是 `_internal`（它含有 web_templates 或 db 目录），于是 `DATA_DIR` 落在**分发包内部** `<exe>/_internal/data`。用户下载新版 zip 解压到同一目录时 `_internal` 被整体覆盖 → `um_rbac.db`（用户与密码）、`instances.db`（数据源）、`.db_key`（加密密钥）、`inspection.db`（巡检历史）、`scheduler_jobs.json`（定时任务）、`reports/` 全部归零；启动时 `init_default_user` 重建 admin → 表现为「重启后密码重置为初始密码」，实则是**每次升级都丢一遍全部本地数据**。
  - 修复（`modules/core/paths.py`）：拆分**资源根与数据根**——`PROJECT_ROOT` 继续指向 `_internal`（只读资源），新增 `DATA_ROOT`，打包版取 **exe 同级**（与分发包分离，升级不再覆盖），开发版仍为项目根；`DATA_DIR` 及其全部派生路径（用户库 / 数据源 / 密钥 / 巡检历史 / 报告 / 日志 / 定时任务 / 知识库）随之落到 exe 同级。
  - 一次性迁移：新增 `ensure_data_dir_migrated()`，打包版首次启动时把 `_internal/data` 整体搬到 `exe 同级/data`（目标非空则跳过，绝不覆盖用户新数据；幂等），在启动最早期随 `ensure_migrated()` 一并执行。新版分发包不含 `data/`（仅空目录 `data/pro_data`），故解压覆盖不会删除旧数据，迁移后数据存活。
  - 验证：新增 `scripts/verify_issue66_frozen_data_dir.py`，在子进程中模拟 frozen 环境（`sys.frozen` + `sys.executable` 指向临时目录）断言路径选择、一次性迁移、幂等不覆盖新数据、开发版行为不变、关键路径全部落在 `DATA_DIR` 之下，20 项全部 PASS。
  - 说明：Docker 版不受影响（容器内非 frozen，`/app/data`）；容器需挂载 volume 方可跨重建保留数据。

## v26.10.22.2 (2026-10-22)
- **新增：定时巡检「中止当前正在执行的那次」+ 启停交互重做（Issue #64）**
  - 背景：此前只能「禁用任务」（阻止下次触发），已经开跑的那次巡检无法中止——线程无法强杀，JVM 子进程只会等到 25 分钟硬超时才被终止，表现为「停不下来」且期间持续占用数据库连接与串行执行名额。
  - 中止机制（`modules/web/scheduler.py`）：新增 `InspectionCancelled` 异常与 `_RunHandle`（取消信号 `cancel_event` / 子进程句柄 `proc` / 阶段 `stage` / 开始时间），并维护运行中巡检登记表 `_running_jobs`。
    - **排队阶段可中断**：等待串行执行名额由一次性 `acquire(timeout=1800)` 改为 0.5 秒分段获取，收到取消信号立即退出且不占用名额。
    - **JVM 类秒级终止**：子进程创建后即登记 `handle.proc`，取消时由取消方直接 `_kill_tree` 终止整个进程树（含 JVM 孙进程）；执行线程通过管道关闭感知中止并抛 `InspectionCancelled`，与真实失败区分（不触发失败告警）。
    - **原生驱动类协作式中止**：在「准备采集 / 数据库采集前 / 插件采集 / 发送通知前」四个阶段边界检查取消信号；Python 线程无法强杀，正在执行的数据库查询会跑完，但该次巡检不再继续后续阶段。
    - `list_jobs` 新增 `executing` / `executing_started_at` / `executing_stage`；`SchedulerManager.shutdown()` 关闭前先取消所有运行中巡检。
  - 启停交互重做（Web UI 定时巡检任务卡片）：
    - 原「启用」复选框改为**「⏸ 禁用 / ▶ 启用」切换按钮**；禁用即持久化 `enabled=false` 并从调度器摘除，**到点不再自动启动**，按钮文案随之切换。
    - 卡片新增**状态徽标**：执行中（橙）/ 已启用（青）/ 已禁用（灰）。
    - **「⏹ 中止」= 结束当前执行 + 同时把该任务置为禁用**（中止后按钮变为「启用」，到点也不再自动启动）。
    - 执行中隐藏「▶ 立即执行」；后端 `_job_func` 增加防重复触发——任务已在执行时，本次触发（到点或手动）直接跳过，不会并发跑第二份。
  - 接口：新增 `POST /api/scheduler/jobs/<job_id>/cancel`。
- **修复：退出时定时巡检的 JVM 子进程残留成孤儿（Issue #64）**
  - 根因：退出走 `os._exit(0)` 强杀，只清理 `modules.web.app` 自己登记的活跃子进程；定时巡检在 `modules/web/scheduler.py` 里 spawn 的 JVM 子进程不在清理范围内，Ctrl+C 后残留占用内存与端口。
  - 修复：新增公共子进程登记表 `modules/core/proc_registry.py`（`register_proc` / `unregister_proc` / `kill_all` / `kill_process_tree`），`app.py` 与 `scheduler.py` 共用；退出钩子 `_request_shutdown` 改为「停采集器与调度器 → 杀全部登记子进程 → 强退」。
  - 退出前显式停止实时监控 / 大屏采样器 / 宿主指标采集器与调度器——这些线程本就是 daemon=True 会在退出时结束，显式停止是为了让「关闭前取消运行中巡检」真正生效。
  - 红线：退出清理只操作**已存在**的实例，绝不走懒加载 getter（调度器的懒加载会 new 实例并 start APScheduler + 恢复持久化任务，等于退出时反而把调度器启动起来）。
- **验证**：新增 `scripts/verify_issue64_scheduler_cancel.py`（30 项断言）与 `scripts/verify_issue64_shutdown_cleanup.py`（18 项断言），全部 PASS。

## v26.10.22.1 (2026-10-22)
- **新增：定时巡检「中止当前正在执行的那次」能力（Issue #64）**
  - 背景：此前只能「禁用任务」（阻止下次触发），已经开跑的那次巡检无法中止——线程无法强杀，JVM 子进程只会等到 25 分钟硬超时才被终止，表现为「停不下来」且期间持续占用数据库连接与串行执行名额。
  - 机制（`modules/web/scheduler.py`）：新增 `InspectionCancelled` 异常与 `_RunHandle`（取消信号 `cancel_event` / 子进程句柄 `proc` / 阶段 `stage` / 开始时间），并维护运行中巡检登记表 `_running_jobs`（`_register_run` / `_unregister_run` / `get_run_handle` / `running_snapshot`）。
    - **排队阶段可中断**：等待串行执行名额由一次性 `acquire(timeout=1800)` 改为 0.5 秒分段获取，收到取消信号立即退出且不占用名额。
    - **JVM 类秒级终止**：子进程创建后即登记 `handle.proc`，取消时由取消方直接 `_kill_tree` 终止整个进程树（含 JVM 孙进程）；执行线程通过管道关闭感知中止并抛 `InspectionCancelled`，与真实失败区分（不触发失败告警）。
    - **原生驱动类协作式中止**：在「准备采集 / 数据库采集前 / 插件采集 / 发送通知前」四个阶段边界检查取消信号；Python 线程无法强杀，正在执行的数据库查询会跑完，但该次巡检不再继续后续阶段。
    - `list_jobs` 新增 `executing` / `executing_started_at` / `executing_stage` 字段；`SchedulerManager.shutdown()` 关闭前先取消所有运行中巡检，顺带消除「服务被杀 → JVM 子进程残留成孤儿」的隐患。
  - 接口与界面：新增 `POST /api/scheduler/jobs/<job_id>/cancel`；Web UI 定时巡检任务卡片在执行时显示「⏳ 执行中」徽标与「⏹ 中止」按钮（带确认弹窗，说明两类数据库的不同中止方式），并以 5 秒轮询刷新执行状态（页面不在前台不轮询）。
  - 验证：新增 `scripts/verify_issue64_scheduler_cancel.py`，6 组 18 项断言全部 PASS（登记与注销、取消信号、子进程终止判定、阶段检查点、`cancel_job` 返回值、排队可中断且不占名额、`list_jobs` 执行中状态、路由注册）。

## v26.10.22.0 (2026-10-22)
- **修复：Oracle 监控大屏 QPS 偶发冲高（Issue #63）**
  - 取值口径（未变，仅补充说明）：Oracle 取 `v$sysstat` 的 `execute count`（**实例级**累计计数，含递归 SQL 与 `DBMS_SCHEDULER` 定时任务），相邻两次采样做差除以时间差，采样间隔 15 秒；大屏顶部 QPS 为**所有已纳管实例求和**。同一库若同时配置「原生 oracledb」与「JDBC」两条数据源，同一计数器会被采两遍，KPI 翻倍。
  - 根因与防护缺口：① RAC / 负载均衡下 `v$sysstat` 是实例级视图，两次采样落到不同实例时做差可得到任意大值，而快照里已采到的 `instance_number` / `db_unique_name` 从未参与一致性校验；② 速率计算只做 `max(差值÷时间差, 0)`，只挡负数不封顶，异常大值原样上屏；③ 实例重启导致计数器归零时被兜底显示 0，形成「突然掉零」假谷。
  - 修复（`modules/monitor/screen_metrics.py`）：新增三层防噪 —— **采样身份一致性**（`instance_number` + `db_unique_name` 变化则该样本作废，标记 `instance_changed`）、**时间差有效性**（实际间隔 < 采样间隔 30% 判为调度抖动丢弃，标记 `dt_too_small`）、**尖峰封顶**（超物理阈值记为采样异常、原值留档于 `qps_raw`，不进入 KPI 汇总与迷你趋势，标记 `spike`）；计数器回退标记 `counter_reset` 不再兜底显示假 0。
- **修复：Oracle 慢查询「平均耗时 = 最大耗时 = 总耗时」恒成立（Issue #63）**
  - 根因：`v$sql.elapsed_time` 是该 SQL 至今的**累计总耗时**（微秒），既不是平均值也不是单次最大值；实时监控慢查询 SQL 把同一字段同时填进三列，任何执行次数下三列都恒等（只执行 1 次时「碰巧」看起来正常）。同一项目的巡检链路口径本就是正确的，属实时监控这条漏改。
  - 修复（`modules/monitor/queries.py`）：`avg_time_s` = `elapsed_time / NULLIF(executions, 0)`；`max_time_s` = `v$sql.max_elapsed_time`（单次最慢）；`total_time_s` 保持累计值。附带修三处：补 `executions > 0`（不再混入从未执行的 SQL）、`module != 'DBMS_SCHEDULER'` 改 `NVL(module,'x')`（原写法在 module 为 NULL 时静默丢行）、补 `child_number = 0`（只取父游程，避免同一 SQL 重复出现）。
  - 兼容性：11gR1 的 `v$sql` 无 `max_elapsed_time` 列（ORA-00904），新增降级 SQL 以 avg 充当 max；`modules/monitor/engine.py` 把 ORA-00904 / invalid identifier 纳入 fallback 触发条件（此前该类错误不触发降级，直接导致慢查询页签整体失败）。
  - 验证：新增 `scripts/verify_issue63_oracle_metrics.py`，27 项断言全部 PASS（口径拆分 / 两字典不互相覆盖 / 速率语义 / 三层防噪 / 首轮无 prev）。
- **文档：README 统计数据口径实测修正**
  - 里程碑表与头部标语原为历史宣传数：Docker 拉取 28,000+ → **29,000+**（Docker Hub API 实测 29,933）、Stars 171+ → **170+**（实测 175）、Forks 58+ → **60+**（实测 60）。
  - 数据库类型「30+」→「**20+**」：`DB_TYPE_CATALOG` 31 个 key 是驱动目录注册数（含未落地巡检的 openGauss / Greenplum / StarRocks / Doris / Hive / ES / TDengine / Oscar / Sybase / SQLite），实际支持 22 种且已按「_jdbc 与不带后缀同库」去重（Oracle 原生 + JDBC 合并、Redis + 集群合并）。
  - 巡检规则「330+」→「**800+**」：实测 `data/inspection.db` 预设巡检查询 836 条（23 个库型模板全为 is_preset），330+ 系 v26.9.8 时期沿用的旧宣传数。
  - 官网（dbcheck.top / raccoonx.cn）同步：巡检规则数更新为 836+。

## v26.10.11.0 (2026-10-10)
- **新增：大屏 Redis/MongoDB 明细自适应（用户反馈：NoSQL 无表空间概念）**
  - Redis 原生采集新增 `CLIENT LIST` 逐客户端明细（conn_rows）与 `SLOWLOG GET` 慢日志明细（耗时微秒→毫秒），`native_collect.py` 三处返回补键；MongoDB 及兜底空状态显示中性文案（连接数汇总 N / 慢查询需开启 profiler），不再误报「不支持连接采集」。
  - 前端 `monitor_screen.html` 新增 `isNoSQL()` 类型判定：抽屉「表空间」tab、节点卡片第 4 行、矩阵卡、主 TopN 面板标题在列表含 NoSQL 实例时自动改称「容量」，SQL 库仍叫表空间不变。
- **修复：大屏「连接数据采集中」误显示「不支持连接采集」（用户反馈：Oracle 重启后窗口期误报）**
  - 根因：引擎本轮尚未覆盖到该实例时（刚重启/新接入/首轮采集竞态）`status=pending`，前端 conn 分支把「未采到」与「真无连接模板」用同一兜底文案混淆。修复：`renderTab` 先判 `detail.info.status`，pending → 新文案「连接数据采集中，请稍候或刷新重试」（`dt_conn_pending` × 9 语言），仅 `status==='unsupported'` 才显示「不支持」；slow/tbs tab 同步加 pending 分支。
- **修复：i18n 非中文语言大面积中文回退（7 语言历史欠账）**
  - 根因：ja/ko/es/fr/de/ru 均为 `XX = dict(ZI)`（拷贝全部中文）+ 局部覆盖块，未覆盖的 key 实际显示中文；zh_tw 另缺 168 键。实测 ja/ko/es/fr/de/ru 各 280–330 键、zh_tw 578 键、en 102 键为中文回退。
  - 修复：以 en 真实英文值回填 7 语言所有中文回退 key（zh_tw 471、ja 222、ko/es/fr/de/ru 各 171），统一在文件末尾追加 `update` 块不改既有内容；en 自身也缺的 ~100 键保留（无法凭空生成）。近期新增的「容量/连接/慢查询」8 键单独终校，确保目标语言翻译压过回填。
- **修复：侧边栏菜单分组与菜单项硬编码中文（用户截图反馈）**
  - 根因：`.nav-section` 7 个分组中 6 个（智能巡检/巡检报告/AI 与知识/变更安全/监控运维/数据源与配置）及 6 个菜单项（系统字典表/SQL审核/安全自治/智能基线/拓扑巡检/信创合规）的 `<span>` 纯硬编码中文、无 `data-i18n` 属性。
  - 修复：`index.html` 12 处补 `data-i18n`（新键 `webui.nav_group_*` / `webui.nav_*`，信创合规复用已有 `menu.xinchuang`）；i18n 11 新键 × 9 语言（zh/en 直编 + 7 语言末尾追加块）；`/api/i18n` 全量导出自动下发无需注册。

## v26.10.10.2 (2026-10-10)
- **修复：监控大屏表空间剩余率误告警（Issue #61，Oracle/DM）**
  - 根因：大屏 `screen_metrics.py` 的 `ORACLE_TBS_SQL`/`DM_TBS_SQL` 用「当前已分配字节」当分母、忽略 datafile 的 `AUTOEXTEND` 上限 `MAXBYTES` → 表空间还能扩展时剩余率被低估、误触发告警；列名取值又按精确小写 `r.get('name')`，而 oracledb/dmPython 返回**大写**列名（`NAME`/`TOTAL_MB`）→ 全取空（前端显示 name 空、0/0）。
  - 修复：两 SQL 增加 `max_mb = SUM(CASE WHEN autoextensible='YES' THEN GREATEST(maxbytes,bytes) ELSE bytes END)`（最大可用容量）；新增 `_tbs_free_pct(total,max,free)` 优先按「最大可用容量」算剩余率（`MAXBYTES=0` 未知上限时安全退化回旧口径）；8 处表空间块（`r.get(...)`）全部换 `_find_key`（大小写无关），对 PG/MySQL 小写驱动行为不变。DB2 本就用最大容量口径无需改。
  - 验证：`_tbs_free_pct` 5 用例（autoextend 大余量 100/1000/10→91.0%、无 autoextend 不变、MAXBYTES=0 回落、真满 1.0%、零 total 返回 None）全过；模拟 Oracle 大写行取列 name/剩余率正确。
- **修复：Oracle/Oracle_jdbc 大屏「连接会话」明细为空（用户反馈）**
  - 原 `ORACLE_CONNECTION_SQL` 除 `v$session` 外 `LEFT JOIN v$sql` 取 sql_text + 两条关联子查询；监控账号通常无 `V_$SQL` 的 SELECT 权限 → `ORA-00942` 整条查询失败 → `conn_rows` 空 → 大屏显示「可能不支持连接采集」。收敛为**纯 `v$session`** 查询（与已验证可用的 `lock_health` 同源），保留 username/state/duration_h/current_sql(降级 sql_id)/schemaname/machine/program；下游 `_collect_conn` 不依赖被删列。
- **修复：多类型大屏「连接会话 / 慢查询」一律「不支持连接采集」（用户批量反馈）**
  - 根因：`CONNECTION_TEMPLATES`/`SLOW_QUERY_TEMPLATES` 仅覆盖少数类型，所有 PG 线协议国产/衍生库（kingbase/highgo/opengauss/greenplum/halodb/vastbase）与 MySQL 线协议库（starrocks/doris）漏注册 → `_collect_conn` 恒返「不支持的类型」→ 前端误导文案；`_create_connection` 的 PG 分支也未含 highgo/halodb/opengauss/greenplum（hgdb 归一 highgo 后原 'hgdb' 分支成死代码），原生连接也建不起来。
  - 修复：`CONNECTION_TEMPLATES`/`SLOW_QUERY_FALLBACK_TEMPLATES` 补 10 键（8 PG 系→`PG_*_SQL`、2 MySQL 系→`MYSQL_*_SQL`），`MAX_CONN_QUERY_SQL`/`MAX_CONNECTION_DEFAULTS` 同步；`engine.py` 原生分派补 starrocks/doris（mysql 分支）、highgo/halodb/opengauss/greenplum（PG 分支）、default_db 补 highgo/opengauss/greenplum。YashanDB 用自有驱动非 PG 视图，刻意不纳入（避免必失败查询）。
- **修复：连接采集可见性 + 空状态 UX 误导**
  - `jdbc_collect_cli.py` 返回的列名强制 `.lower()`，与 `engine.py` 原生路径一致，消除 JDBC 类型明细列名大写隐患。
  - 大屏连接会话 tab 区分三态：① 类型真不支持（如 redis）→「可能不支持连接采集」；② 采集失败 → 透传**真实错误红字**（如 `ORA-00942`/JDBC 连接失败），不再一律误导为「不支持」；③ 已连接但无其它活跃会话（如仅监控自身连接，OB/PG processlist 排除自身后 0 行）→ 中性文案「已连接成功，当前无其它活跃会话」。改动：`screen_metrics.py`（记 `conn_err`/`conn_no_sessions`）、`app.py`（透传）、`monitor_screen.html`（分支渲染）、`i18n` zh/en 新增 `screen_dt_conn_empty`。
- **修复：Vastbase 默认库映射（用户纠正血缘）**
  - `engine.py` `_create_connection` 的 `default_db` 对 vastbase 原映射 `'vastbase'`，但 Vastbase（海量 G100）基于 openGauss 内核（openGauss 源自 PG 9.2 分支），两者均保留 PG 兼容层、默认库为 `postgres`；统一改为 `'postgres'`（与同分支 opengauss/greenplum 一致），消除用户未填 database 且实例无 vastbase 库时连失败隐患。

## v26.10.10.1 (2026-10-10)
- **新增：Vastbase G100 实时监控深采接入**——`metrics_collector` 三处补登记 vastbase（psycopg2 直连分支 / `_collect_postgres` 深采 / 计数器集），首页实时监控对海量实例由「端口可用性 + 连通性诊断」降级图自动切换为「吞吐（QPS/TPS）+ 连接数」深采图表，前端零改动（深采键自动识别）。实测：`pg_stat_database` 全通，`rate_xact_commit` 等差值速率与 `numbackends` 连接数正常产出；复制延迟因 9.2 内核无 `replay_lag` 列容错降级（与金仓等同内核一致）。

## v26.10.10.0 (2026-10-09)
- **新增：Vastbase G100（海量数据库）全链路接入**
  - `vastbase_jdbc` 插件七件套（available+enabled 双份）：复用 openGauss JDBC 驱动（`org.opengauss.Driver`，内核同源协议兼容），8 章 20 查询模板（pg_catalog/pg_stat_* 实测适配：`pg_authid` permission denied → `pg_roles`、Vastbase 特有 GUC `password_encryption_type`、无 `pg_hba_file_rules`/`pg_stat_archiver` 视图已剔除）、8 条基线（`password_encryption_type == '0'` 判 md5 弱加密 HIGH）、官方 logo（vastdata.com.cn SVG 矢量渲染 128×128）。
  - 驱动登记四处：`drivers/vastbase/6.0.5/opengauss-jdbc-6.0.5.jar` + `drivers_seed.json` + `driver_registry.py`（DB_TYPE_CATALOG `xinchuang: True` 国产 + JDBC_PLUGIN_TO_CATALOG）+ `jdbc_connector.py` profile；`templates/vastbase_wordtemplates_v1.0.docx` 官方 Word 报告模板。
  - 前端接线：index.html 8 处（_JDBC_CATALOG/首页 logo 墙/dbLogos/模板编辑下拉/STATIC_DB_ICONS/PH_MAP/DB_GROUP_MAP/关于页芯片）+ monitor_screen 大屏图标 + i18n zh/en 各 2 处；规则引擎 `pro/rules/builtin/vastbase.yaml` 15 条（连接/内存/性能/备份/锁/维护/安全/系统资源，实测命中容器弱配置）。
  - JVM 稳定性收口（与 HGDB/UXDB 同根因系列）：测试连接新增 `_ct_vastbase` 走 `run_jdbc_test_subprocess` 子进程隔离（vastbase 无 `_jdbc` 后缀，`_plugin_conn_fallback` 守卫拦不住）；`JVM_INSPECTION_DB_TYPES`（app.py + jdbc_inspection_cli.py，覆盖正式巡检/聊天巡检/定时巡检）与智能诊断 `INTEL_JVM_DB_TYPES`（inspection_runner.py + intel_inspection_cli.py）补 vastbase，根除「开始巡检卡死」（进程内 startJVM 钉死 gevent hub）。
  - 慢查询分析：新增 `VastbaseSlowQueryAnalyzer`（openGauss 内核容器实测适配：无 `pg_stat_statements`、`dbe_perf.*` permission denied、`pg_stat_activity` 无 `wait_event`/`wait_event_type` 列 → `waiting`/`enqueue` 映射保持报告渲染同构）；索引健康注册 vastbase → `analyze_pg_indexes`（容器实测 `pg_stat_user_indexes` 等全通）；e2e 全链路验证（连接→20 查询→AI 诊断→报告生成，0 错误）。
  - 官网兼容性芯片墙新增 Vastbase G100 芯片 + 数据库类型口径 22→23。
- **修复：UXDB 慢查询分析静默跳过**
  - `slow_query.py` 新增 `UxdbSlowQueryAnalyzer` 并注册 `uxdb`：UXDB 为 ux_catalog 改名系内核（插件实测 `ux_catalog.ux_stat_activity`/`ux_locks`，Oracle 风格 `sys.v$instance`，驱动 `com.uxsino.uxdb.Driver`），长查询快照 `ux_stat_activity` 主路 + 标准 `pg_stat_activity` 兜底，全链路单条容错；待有活跃实例后实测校准。
- **增强：skill 慢查询副本工厂表 5→9 类型**
  - `modules/skill/dbcheck/scripts/slow_query_analyzer.py` 补 `mariadb`/`hgdb`/`sqlserver_jdbc` 别名映射，移植 `VastbaseSlowQueryAnalyzer`/`UxdbSlowQueryAnalyzer`（docstring 同步）。
- **里程碑：Docker 镜像下载量突破 300,000**

## v26.10.9.1 (2026-10-08)
- **新增：HaloDB（羲和数据库）全链路接入**
  - 连接/巡检/监控/智能分析/基线/规则引擎全打通：复刻 PG 系（kingbase/ivorysql）套路，JDBC 复用 postgresql-42.7.13.jar（`jdbc:postgresql://`），psycopg2 直连回退；openHalo initdb 默认管理库为 `halo0root`，业务库默认 `halo`，库名自动修正（''/'postgres'→'halo'）。
  - 覆盖清单（13 处）：新建 `modules/entrypoints/main_halodb.py`（HaloDBInspector，db_type='halodb'）；`init_db.py` 新增 `HALODB_DEFAULT_CHAPTERS` 20 章（含 `database_compat_mode` 兼容模式检查）并注册默认模板；`web/app.py` task_configs 加 `halodb`（smart_analyze 复用 `smart_analyze_pg`）+ 库名修正 + 报告文件名识别；`engine.py`/`findings.py`/`lock_health.py` 类型归一；`run.py`/`web/api.py` CLI 与外部 REST API 补齐；`dal.py` 内置基线种子 11 条 + `config_baseline.py` 默认清单 8 条（重启幂等自动补齐）；新建 `modules/pro/rules/builtin/halodb.yaml` 规则 12 条；`driver_registry.py` 注册 halodb（xinchuang: True，国产）；`i18n` zh/en 新增 `webui.halodb_*`；前端模板编辑器下拉加 HaloDB。
  - 真连验证：openHalo 容器（127.0.0.1:15432）测试连接 + 全量巡检 PASS（20 章采集、docx 报告生成、智能分析输出 PG 系建议）；三步验证 compileall → import web_ui → discover_plugins()==11。
- **修复：Oracle 11g 巡检 opatch_history ORA-00942 + 版本模板选择（用户反馈）**
  - 根因三层：① `registry$history` 仅 SYS/SYSDBA 可查（未授权 DBA 角色），非 SYSDBA 连接必报 ORA-00942，属 Oracle 字典权限特性，与模板选择无关；② 完整巡检路径（`main_oracle_full`）自动取默认模板从不传版本号 → 11g 永远错拿 12c+ 默认模板（内含 5 处 `FETCH FIRST`，11g 必挂 ORA-00933）；③ `Oracle 11g 巡检模板` 播种 `is_default=0`，而 `get_default_template` 版本匹配要求 `is_default=1` → 11g 版本匹配形同虚设。
  - 修复：`engine.py` 错误分类器新增 ORA-00942 识别（含 JDBC 中文报错「表或视图不存在」，原先漏分类落「查询失败」），提示明确指向 SYSDBA 权限；`main_oracle_full` 自动选模板传入 `db_version_major`，11g 及以下自动命中 `Oracle 11g 巡检模板`；`init_db.py` 11g 模板 `is_default` 0→1（与 12c+ 模板各占一个默认位，`update_template` 本按 11g/非11g 分组互斥），播种存在性检查按版本分组（原 `LIMIT 1` 无 `ORDER BY` 命中不确定），存量库默认标记缺失按名称兜底补齐（不重建、不撞 UNIQUE 约束）。
  - 验证：分类器 4 用例（ORA-00942 中/英/权限/其他）全对；播种三场景（全新库 11g→11g 模板、19c→默认模板；存量 is_default=0 自动补齐；幂等重跑不重复播种）全过。
  - 用户侧消除 opatch_history 警告（二选一）：数据源勾选 SYSDBA 连接；或 SYS 执行 `GRANT SELECT ON sys.registry$history TO <巡检账号>;`

## v26.10.9.0 (2026-10-08)
- **修复：SQL Server（含 sqlserver_jdbc 型）吞吐 QPS/TPS 全链路缺失（用户反馈，sa 账号仍无 QPS）**
  - 根因三层：① 深采 `_connect`/`_collect_deep`/`COUNTER_KEYS` 均不认 `sqlserver_jdbc`（插件型实例整条深采链路断，详情页只剩 TCP 探测数据）；② `_collect_sqlserver` 原 SQL 带 `object_name LIKE '%SQL Statistics%'` 过滤，而 `Transactions/sec` 属 'Transactions' 对象 → TPS 计数器漏采，且吞吐计数未入速率白名单、无 `rate_*` 序列；③ `sys.dm_os_performance_counters` 的 counter_name **随服务器语言本地化**（中文实例返回「批请求/秒」「事务数/秒」），英文 IN 清单查 0 行 → 监控大屏 QPS 恒空（连接数正常、sa 权限正常，唯独 stat 空）。
  - 修复：`_connect`+`_collect_deep` 元组加 `sqlserver_jdbc`（pyodbc 直连，与监控大屏同口径，绝不走 JVM）；`COUNTER_KEYS` 补 `sqlserver_jdbc` 键并纳入 `mssql_batch_requests`/`mssql_transactions`；`_collect_sqlserver` 去 object_name 过滤、计数器名英/中双语匹配（`N'批请求/秒'`/`N'事务数/秒'`）、TPS 按多库求和（Transactions/sec 每库一行）；监控大屏 `screen_metrics.py` 新增 `SQLSERVER_COUNTER_MAP`（英/中名 → 统一指标键），stat SQL 的 IN 清单由 map 派生永续同步，大屏 TPS 同改多库累加（原只取最后一行、数值偏低）。
  - 验证：mock 5 项全过（大屏中文名解析 / COUNTER_KEYS 三键齐备 / 深采中文名解析 / `_collect_deep('sqlserver_jdbc')` 路由 / `rate_mssql_batch_requests`+`rate_mssql_transactions` 序列生成）；三步验证 compileall → import web_ui → discover_plugins()==11（含 sqlserver_jdbc）。
- **修复：监控大屏「全库 QPS 趋势·按实例」实例不全 + 线条同色（用户反馈）**
  - 根因：① `.slice(0, 8)` 只取最新 QPS 最高的 Top8，QPS 为 0/低的实例被裁掉；② 线色取 `statusColor(n.status)` 按实例状态着色，健康实例全为同一绿色。
  - 修复：去掉 Top8 截断，展示全部有趋势数据的实例（展示序按最新 QPS 降序，图例 type:scroll 可翻页）；新增 16 色 `TREND_PALETTE` 每实例一色，按实例名序稳定分配（刷新/重排后同实例颜色不跳变）。

## v26.10.8.3 (2026-10-08)
- **改进：监控大屏 OceanBase 表空间「需 ANALYZE TABLE」常驻弱提示（用户反馈）**
  - 背景：OceanBase MySQL 租户的 `information_schema.tables.data_length/index_length` 在对该库执行 `ANALYZE TABLE` 之前为 NULL/0（现有 `COALESCE` 只兜底成 0、**不保证数值准确**），用户反馈表空间显示数值不准确。MySQL/MariaDB/TiDB 由存储引擎自发维护、Oracle/DM 走 `dba_data_files`、PostgreSQL 走 `pg_database_size()`，均无需 ANALYZE——唯有 OB 有此问题。
  - 修复：后端 `screen_metrics.assemble_overview` 新增 `tbs_analyze_hint` 标志（`any(normalize_db_type(db_type)=='oceanbase' for n in nodes)`，与现有 OB 查询路径同一归一化口径）；前端监控大屏表空间面板（`#tbs-list`）上方常驻一条淡蓝弱提示「OceanBase 表空间统计取自 information_schema，需对业务库执行 ANALYZE TABLE 后才准确，未执行时可能为 0 或估算值」，按 `tbs_analyze_hint` 显隐，不依赖表空间有无数据都显示。新增 zh/en 双语文案 + `.tbs-hint` 样式。

## v26.10.8.2 (2026-10-08)
- **修复：Oracle（含自定义端口）监控大屏误报宕机（用户反馈）**
  - 根因：监控的 `oracle_jdbc` 采集走 JDBC 子进程通道（`MonitorEngine._jdbc_run_batch` → `jdbc_collect_cli.py` → `open_jdbc_connection`），该链路的 payload **只传 `database` 占位、漏传 `service_name`/`sid`/`use_sid`/`sysdba`**；`build_jdbc_url` 对 `oracle_jdbc` 的回落逻辑 `_svc = service_name or 'ORCLCDB' or _db` 在 `service_name` 缺失时落到硬编码默认 `ORCLCDB`，丢弃真实服务名 → `ORA-12514` 监听不认识该服务 → 连接失败 → 大屏判宕机。而**测试连接**走 `oracle_jdbc` 插件的 `test_connection`（显式传 `service_name`），故测试过、监控挂。该回归自 JDBC 子进程监控方案引入（`a0a5fef`，2026-09-15）起就存在。用户反馈的「自定义端口」实为**误判**——端口在 payload 中本就正确传入（`int(payload.get('port') or 0)`）。
  - 修复：`_jdbc_run_batch` payload 补全 `service_name`/`sid`/`use_sid`/`sysdba`（`sysdba=true` 时透传 `internal_logon=sysdba`，避免 sys 用户 ORA-28009）；`jdbc_collect_cli.py` 透传上述字段；`build_jdbc_url` oracle_jdbc 回落改为 `service_name or _db or default`，防御性避免真实服务名被 `ORCLCDB` 覆盖。
- **修复：根治监控日志混入巡检日志（issue #59 收尾）**
  - 根因：巡检任务与监控后台线程同为进程内线程，共用同一 stdout；监控用 `print('[Monitor] ...')` 直接写控制台且无分类标签，污染共享控制台、且无按分类过滤的视图。
  - 修复：新建中央日志中枢 `modules/loghub.py`（线程安全环形缓冲 3000 条 + 按 logger 名派生 category + `MonitorConsoleFilter` 将 `dbcheck.monitor` 剥离共享控制台 + 监控专属 `monitor.log`）；监控日志统一改走 `logging.getLogger('dbcheck.monitor')`；巡检/诊断经 `_emit` 闭包写入中枢；新增「运行日志」导航页（全部/巡检/定时巡检/智能诊断/监控/系统 五类过滤芯片 + 关键字搜索 + 自动刷新），由 `GET /api/loghub` 按 category/level/search 过滤供给。监控噪声自此彻底离开共享控制台，且巡检日志可按分类过滤。

- **修复：OceanBase 监控大屏表空间 / QPS-TPS 缺失（用户反馈）**
  - 根因：① 大屏 `screen_metrics.py` 对 oceanbase 直接套 MySQL 家族的 `SHOW GLOBAL STATUS`——OB 不提供 Queries/Com_commit/Com_rollback/Innodb_* 计数器，QPS/TPS 差值恒为空；② 表空间容量查 `information_schema.tables` 的 `data_length+index_length`，OB 未 ANALYZE 前这些列 NULL/0 → SUM 全 NULL 显示 0；③ 监控页深采 `metrics_collector._collect_oceanbase` 的 `COUNTER_KEYS['oceanbase']` 只认 `queries`（OB 不返回）→ 无 `rate_*` 序列 → 前端判「暂不支持深采」。
  - 修复：大屏改用 OB 原生 `gv$sysstat`（聚合全 observer，失败退 `v$sysstat`）stat_id 口径（与 OCP 官方一致）：QPS=stat_id 40000/40002/40004/40006/40008、TPS=30005、缓存命中=50008/50009；表空间 SQL 加 COALESCE 防 SUM 全 NULL；深采补 `ob_qps`/`ob_tps`/`buffer_cache_hit_pct`，`queries` 缺失时用 `ob_qps` 兜底 → 吞吐图出序列。
- **修复：OceanBase 新建数据源测试连接 2013（用户反馈）**
  - 根因：`(2013, 'Lost connection...')` 是 pymysql 元组格式，必来自 pymysql 回退（JDBC 异常形态不同）——该环境 OB JDBC 驱动未装/不可用 → 回退 pymysql → 连上 OB 后首个查询被断。OB 连接握手 lazy，执行首查询才校验 `user@租户` 与 host 白名单（`'user'@'localhost'` 仅本机），不通过即断开。另有两短板：`run_jdbc_test_subprocess` payload **丢弃 database**；pro 端点 `_ct_oceanbase` 直接 `pymysql.connect().close()` 裸抛 2013 无诊断。
  - 修复：`jdbc_test_cli._oceanbase_native_fallback` 捕获 2013/2006 翻译为 OB 专属诊断（user 须 `@租户` / `GRANT...@'%'` 远程授权 / 上传官方 JDBC 驱动）；诊断文案智能检测 user 是否已带 `@`，已带则不再把「未带租户」列主因；`test_oceanbase_connection` 透传 database 进 `extra_kwargs`（修漏传）；`_ct_oceanbase` pro 分支复用专属回退且不再强制 `sys` 库。

## v26.10.8.0 (2026-10-08)
- **修复：AI 助手巡检/诊断多数据源串库（issue #59 防护）**
  - 根因：AI 助手聊天巡检经 `match_datasource` 模糊匹配已保存实例，多数据源时贪心取列表首个、可能连到其它实例；同时后台监控采集日志与巡检日志混流同一 stdout，造成「单源正常、多源串库」的错觉。
  - 修复：AI 助手解析出要巡检的数据源后，先列出全部候选（名称+类型+地址+instance_id）让用户确认，唯一候选才直跑；候选按钮携带 instance_id 回传，后端显式按 id 直取实例、跳过名称模糊解析，杜绝二次反问与选错；`match_datasource` 改为精确优先 + 唯一子串才采用 + 歧义返回 None 交由上游反问。
- **修复：Oracle 11g 监控 SQL 兼容（ORA-00933）**
  - 根因：`monitor/queries.py` 对 12c+ 使用 `FETCH FIRST N ROWS ONLY`，Oracle 11g 不识别该语法。
  - 修复：统一改写为 `SELECT * FROM (...) WHERE ROWNUM <= N`，Oracle 全版本兼容。
- **改进：巡检/监控日志隔离**
  - 巡检任务增加 `[巡检] ===== 开始/结束 =====` 包络行（含目标实例 host:port + db_type）；后台监控采集线程命名 `MonitorCollector` 并在开头打印独立任务标识与 `[Monitor]` 前缀，便于在共享 stdout 中区分两条任务。
- **改进：AI 诊断失败不再向用户暴露内部错误**
  - 新增 `_friendly_ai_failure` 把连接被拒绝/超时/鉴权/解析失败等底层异常翻译为面向用户的中文原因，过滤 `http://`、WinError、`<urlopen error>`、urllib 堆栈路径；原始异常仅 `logging.debug(exc_info=True)` 留存，不再写进巡检报告与前端面板的 AI 诊断结论。
- **优化：AI 助手候选确认 UI**
  - 候选数据源按钮重做为主题化胶囊芯片（accent 圆点 + 数据源名 + db_type 徽标，深浅主题自适应），替代原 Bootstrap outline 按钮。

## v26.10.3.0 (2026-10-03)
- **修复：Oracle JDBC 监控大屏误报宕机 (issue #58)**
  - 根因：`instances` 表缺失 `jdbc_url` 列，测试连接虽能经表单直传完整 JDBC URL 通过，但监控采集在配置 rev 变化时从数据库重载会丢失该字段，回退用 host(IP)/service_name 重建连接串（如 `@//IP:1521/ORCLCDB`），对实际 SID/service 不符的 Oracle JDBC 数据源触发 `ORA-12514`，大屏误报实例宕机。
  - 修复：为 `instances` 表新增 `jdbc_url` 列——ALTER 幂等迁移旧表、CREATE TABLE 补列、INSERT 写入完整 JDBC URL；监控采集在 `jdbc_url` 非空时原样透传，重载后保留用户配置，不再回退重建。
  - 提示：升级后请对受影响 Oracle JDBC 数据源「编辑 → 保存」一次，将完整 JDBC URL 落库即可根治。

## v26.10.2.0 (2026-10-02)
- **P2 信创合规态势：库型维护合并 + 替换决策化**
  - 信创合规页新增「库型维护」单一入口，合并原「分类管理」与「国测认证」两个维护界面；去掉逐库信创判定切换（判定固定为权威默认 / 自定义指定），列表仅保留国测 / 非国测切换按钮。
  - **国外数据库待替换清单升级为「替换决策依据」**：为全部 14 种国外库编写结构化替代元数据（同源 / 兼容 / 适配关系 + 改动量 少 / 中 / 多 + 主要差异 + 推荐理由），列表支持行内展开决策卡与「同源优先 / 国测优先 / 改动少优先」排序；诊断中心国外库提示同步展示关系 / 改动量 / 国测维度。
  - **自定义库型独立管理**：新增 `xinchuang_custom_types` 表，固化 Vastbase / TDSQL / He3DB / HaloDB / NetrixDB 五个国产 + 国测库型为初始数据；添加自定义库型时可指定国产 / 国外 / 国测，**国外库不可标记国测**（前端联动禁用 + 后端双兜底）；旧自定义记录平滑迁移并大小写归一。
  - 修复库型维护删除接口 `sqlite3.Connection.rowcount` 误用导致的报错；`driver_registry` 库型归一化保留原始大小写（去 `_jdbc` 后缀 + `hgdb→highgo`），手工添加库名不再被强制小写。

## v26.9.30.0 (2026-09-29)
- **新增：数据源 JSON 全量导出 / 导入（升级迁移利器）**
  - 数据源管理页新增「⤓ 导出 / ⤒ 导入」：全保真导出连接参数 + SSH 隧道 + 分组信息，弥补旧 CSV 导出不含密码、缺 SSH/MongoDB/TLS 扩展字段的短板，升级后一键恢复全部数据源。
  - 导入采用 merge 模式：同 ID 覆盖更新、新数据源自动新增；密码按本机密钥**重新加密存储**，跨机导入无需关心导出方密钥；脏数据自动跳过并给出原因。
  - 安全门控：含密码导出仅管理员可用（否则 403 自动降级为无密码导出）；导出范围限定当前身份可见集合，防越权。
- **修复：sqlserver_jdbc 在 Java 8 环境连接失败（UnsupportedClassVersionError）**
  - 根因：JVM 选择策略 JDK 8 优先（兼容 ojdbc6 等老驱动），而捆绑的 mssql-jdbc 13.4.0 仅含 jre11 变体（Java 11 字节码），Java 8 加载即抛 class file version 55.0 错误。
  - 修复：捆绑官方 `mssql-jdbc-13.4.0.jre8.jar`（字节码兼容一切 Java 8+ 环境）；新增 JVM 感知的驱动配对引擎——按 jar 名解析所需 Java 版本、探测运行时 JVM 主版本，激活驱动不兼容时自动切换已登记或磁盘上的兼容变体；报错文案附带修复指引。
  - 该机制对所有 `*_jdbc` 插件生效，同类「驱动与 JVM 代差」问题自此根治。

## v26.9.29.0 (2026-09-29)
- **新增「智能基线」页（跨实例 Fleet Intelligence）**
  - **无监督基线学习**：对全部纳管实例按「小时」分 24 桶学习各指标一天内不同时段的正常波动区间（P50/P95 插值分位数），漂移检测用方向敏感的鲁棒 z 分数（≥2 警告 / ≥3 严重）；**容量预测**线性外推触顶日期，已越界立即报告（days_to=0 直接 critical）。
  - **页面能力**：实例排行（基线覆盖率/漂移/容量风险统计）、一键学习全部、下钻抽屉（基线状态 / 漂移检测条 / 容量预测 / 联动处置）；旧 schema（星期×小时 168 桶含 dow 列）自动探测迁移重建。
- **新增「拓扑巡检」页（DB Twin，大屏拓扑之上的智能叠加层）**
  - **复合健康分 0-100**：漂移/容量/实时状态复合扣分，宕机一票否决（0/危急），无智能数据不凭空给分；节点色按健康档位、连线色区分（ADG 蓝 / RAC 灰 / 手动 teal）。
  - **关系自动+手动**：自动识别 Oracle ADG 主→备与 RAC 姊妹线；支持手动声明跨库型依赖连线（主从/集群/容灾/应用依赖/自定义，自连/重复/未知语义拦截）；**24 小时历史回放**；节点下钻直接联动 ⚡触发自治闭环 / 跳转基线下钻。
- **巡检组件化 + 工作流市场**
  - 工作流新增 `inspect` 节点引用章节级巡检组件（`insp:<模板>:<章节>`），支持声明式 `when` 条件（min_severity / min_findings / source，纯数据无 eval）；组件市场提供 3 个内置 runbook（性能三查/容量体检/会话速查）+ JSON 导入导出（同名去重）。
  - **组件面板紧凑化**：巡检组件单组收纳 + 库型徽章、大方块改单行（高度降约 70%）、分组可折叠带计数、搜索按库型命中自动展开。
  - **混合库型防呆**：同一模板混用不同库型组件执行必失败——拖入/属性改 ref 时 toast 提醒，保存时模态确认（说明后果并建议 `match_title` 跨库方案，可强制保存）。
- **安全自治闭环增强**
  - **修复提案抽取只扫 plan.steps 导致 SQL 编辑框空挂**：改为递归遍历整个诊断 JSON 抓 ```sql``` 块 + 写类语句过滤；零提案落 `no_proposals` 终态不再空挂 pending_approval，「重开」加守卫——治好「SQL 编辑不了 / 没有重开按钮」。
  - 基线下钻/拓扑下钻「触发自治闭环」按钮即时反馈（同步接口执行数十秒，点击立即禁用 + 进度提示，防连点）。
- **修复监控大屏两类「实时监控有数据但大屏显示宕机」**
  - **MySQL 5.7**：连接采集 SQL 使用 `COUNT(*) OVER (PARTITION BY ...)` 窗口函数（8.0+ 语法，5.7 报 1064 且无 fallback）→ 改派生表 JOIN，5.7 / 8.0 通用。
  - **oracle_jdbc / uxdb_jdbc**：JDBC 专属数据源曾被归一成 oracle/pg 用 Python 原生驱动直连（忽略 jdbc_url）→ 新增 `JDBC_ONLY_TYPES` 路由强制走 JDBC 子进程批量通道，连接器 id 与模板键分离。
- **UI 调整**
  - 下钻抽屉改为直接覆盖 AI 助手（移除让位偏移）；**AI 助手默认隐藏**，右下角浮动按钮唤出，设置页开关改为「页面加载即展开」；菜单更名：舰队智能→**智能基线**、拓扑孪生→**拓扑巡检**（菜单 key 与数据不变）。

## v26.9.25.0 (2026-09-24)
- **监控大屏新增 Oracle RAC + ADG 拓扑展示**
  - **采集增强**：Oracle 新增 3 个轻量身份查询（权限要求不高于现有 `v$sysstat`）——`v$database`（角色 PRIMARY/STANDBY、`db_unique_name`、open_mode）、`v$instance`（RAC 实例名/编号/主机）、`v$archive_dest`（**主库声明往哪些备库送归档**，主备配对全自动无需手工配置）；transport / apply lag 分开保留。
  - **拓扑视图**：同一 `db_unique_name` 的实例围入**集群虚线框**（簇头标注集群名与主/备角色），同簇主机强制同列保证框体不乱；**主集群 → 备集群 ADG redo 传输线**自适应横/竖走向 + 流动粒子 + 中点延迟牌，备库 down/严重时传输线变红、警告变黄。
  - **实例卡片**：拓扑卡片第 2 行右侧新增主库（绿）/ 备库（蓝）角色徽章；矩阵视图卡片新增 P/S 角色徽章（悬停显示角色 + 集群名），备库卡片始终显示复制延迟。
  - **优雅降级**：低权限查不到 `v$database`、单机 Oracle、历史回放（无该字段）、非 Oracle 库型全部自然回落现有视图，零影响。
- **修复 GitHub Release 发布说明固化问题**
  - **根因**：`.github/release_append.md` 为 v26.9.20.0 时代生成的静态文件且从未随版本更新，CI 原样追加 → 每次 Release 的「主要更新」与 Docker 镜像 tag（硬编码 v26.9.20.0）都是旧内容。
  - **修复**：新增 `scripts/gen_release_append.py`，CI 发版时**从 CHANGELOG.md 动态提取当前 tag 段落**生成「主要更新」，Docker 镜像 tag 按真实 tag 注入；段落缺失时回退提示链接 CHANGELOG，静态文件已删除。

## v26.9.24.2 (2026-09-24)
- **监控大屏新增「实例状态矩阵」默认视图，拓扑连线降级为可切换视图**
  - **背景**：监控实例数量增长后（18+），原拓扑连线区卡片挤成窄竖列、上方大面积空白，信息密度低且无法一眼定位问题实例。
  - **新矩阵视图**（默认）：实例卡片网格铺满中间区——状态顶条色 + 真实数据库 logo + QPS 大数字（按状态着色）+ 近段 QPS 迷你趋势线 + 连接/活跃/表空间或复制延迟 + 连接利用率底条 + 错误 ⚠ 角标；检测中状态呼吸闪烁。
  - **异常置顶**：down/严重 → 警告 → 正常 → 检测中排序，同级按 QPS 降序；可一键关闭恢复纯 QPS 排序。**状态过滤芯片**（全部/严重/警告/正常）带实时计数，点「严重」只看问题实例。
  - **拓扑完整保留**：标题行右侧「矩阵 / 拓扑」切换按钮两种视图下常驻，切回拓扑即恢复原连线图（缩放/拖拽/分页/机柜折叠交互不变）；点击矩阵卡片复用底部详情面板（概览/连接/慢查询/表空间页签）。矩阵模式下跳过拓扑每帧重绘，降低 CPU 占用。
  - 中英文 i18n 同步；实时轮询与历史回放复用同一刷新管线，矩阵自动跟随。
- **修复切换拓扑视图后图示跑到显示区域外且比例过小**
  - **根因**：帧循环按画布内联 `style.display` 判断可见性，而画布初始由样式表隐藏（内联值为空）→ 页面加载起就持续用 0×0 隐藏画布执行视口拟合，算出错误缩放与偏移并被记住；切回拓扑时因实例数未变不触发重拟合。
  - **修复**：帧循环改按视图模式门控；切到拓扑时强制按真实可见尺寸重新拟合；绘制前对零尺寸画布直接跳过，杜绝隐藏画布污染拟合参数。
- **修复矩阵卡片右上角错误角标「!」显示不全**
  - 根因：三角角标的右上削角半径把「!」所在角落削掉了。已将「!」移入三角实心区，并让角标被卡片圆角干净裁切。

## v26.9.24.1 (2026-09-24)
- **修复 PyInstaller 打包遗漏 `cryptography.hazmat.primitives.kdf`，oracledb thin 模式连接报 DPY-3016（Issue #57）**
  - **现象**：Windows 冻结包（v26.9.20.1 起）连 Oracle 报 `DPY-3016: unsupported client library version` / 找不到 kdf 模块，源码直装正常。
  - **根因**：3 个 PyInstaller spec（Windows/macOS/Linux）的 cryptography hiddenimports 为**手工罗列清单**，自 2026-06-04 后未随 cryptography 版本更新，遗漏 `cryptography.hazmat.primitives.kdf` 全部 8 个子模块（pbkdf2/scrypt/hkdf/x963kdf/kbkdf/concatkdf/argon2/kdf）；oracledb thin 模式运行时才动态导入 kdf，PyInstaller 静态分析扫不到 → 打包后缺模块即崩。
  - **修复**（f2bc70f）：hiddenimports 改为 `collect_submodules('cryptography.hazmat')` 自动收集，另补 `cryptography.fernet` / `cryptography.utils` / `cryptography.__about__`；本地构建验证 PYZ 模块数 2652 → 2671，kdf 全部入包。
  - **新增打包验证脚本** `scripts/verify_pyz_kdf.py`：解析冻结包 exe 内嵌 PYZ 目录，核验 kdf 等关键模块是否入包，可对任意发版包复跑。

## v26.9.24.0 (2026-09-23)
- **修复 AI 聊天助手「正在巡检…」永远不结束（HGDB / 国产库必现）**
  - **现象**：在 AI 助手聊天框发「巡检 XXX 连接数」后，界面持续转圈「正在巡检」无结果返回；发「列一下所有数据源」答非所问（LLM 凭空编造）。
  - **根因**：聊天两条链路（SSE 流式 `_stream_inspection_response`、非流式 `/api/chat`）启动巡检时**漏写 `db_info['_db_type']`**，而正式巡检入口 `_run_inspection_subprocess` 已正确写入；`run_inspection_task` 取到 None 直接 `return`，却**未把 `tasks[id]['status']` 置为 error**，前端轮询永远拿到 `running` 无限转圈；同时 JVM 类数据库（HGDB/DB2/SQLServer-JDBC 等）此前没接到子进程通道，会退化到进程内起 JVM 钉死 gevent hub。错误事件用 socketio 单播发到聊天未 join 的 room，用户也看不到。
  - **修复**：新增统一分发函数 `_start_chat_inspection_task`（与正式巡检入口对齐）——补 `_db_type` + `JVM_INSPECTION_DB_TYPES` 命中走 `_run_inspection_subprocess` 子进程 + 分发异常兜底 `status='error'`；`run_inspection_task` 缺 `_db_type` 早返回处补 `status='error'` 双保险；删除两处内联 `task_func_map`。
- **新增「平台数据查询」意图（答非所问 → 直接查平台）**
  - 规则命中「列举词（列出/查看/有哪些/所有/数量…）+ 目标词（数据源/实例/连接…）」时，直接调用 `get_instance_manager().get_all_instances(mask_password=True)` 返回真实清单表格（名称/类型/地址），不再交给 LLM 泛答；SSE 与非流式两路均优先于问答分类接入。
  - `parse_intent` 的 db_type 枚举补全 hgdb/kingbase/ivorysql/mariadb/mongodb/highgo 等，并补 `highgo→hgdb`、`kingbasees→kingbase` 归一化，降低 LLM 猜类型概率。
- **AI 助手贯通智能诊断中心与工作流（P1）**
  - 聊天意图分类扩展为 diagnose / workflow / inspect / qa 四类：「诊断 XX」「根因分析」「启动 XX 工作流」等可直接在聊天框触发智能诊断中心（`hub.dispatch / dispatch_stream` 逐事件流式播报协调员/进度/重规划/Reviewer 结论）或启动工作流任务；SSE 与非流式两路均接入。inspect 关键词移除「诊断」消歧，避免误判为普通巡检。
  - 前端聊天流式渲染补 `type=qa` 分支（此前平台查询 SSE 响应被静默丢弃）。
  - 聊天里「巡检某个具体问题」（如「巡检连接数」「分析一下锁等待」「看下内存使用」）自动识别为定向分析，**直通智能诊断中心**而非全量巡检任务；与诊断中心复用同一 `detect_focus_topic`（主题词+意图词双命中，广谱目标仍走普通巡检），确定性规则不依赖 LLM。
- **智能诊断中心新增第 13 专家「定向分析专员」（focus_analyst）**
  - 解决「让分析一个具体问题却甩出一堆无关结论」：主题+意图双命中进入定向模式（连接/锁/慢查询/内存/容量/复制/缓存/计算/IO 共 9 类主题），编排固定「运行监控 → 深度巡检 → 定向分析」并**抑制重规划**追加无关专家；确定性编排优先于 AI 编排。
  - 三层分析降级：BIC-QA 已配置优先知识库分析 → 未配置走已配置 AI 模型从巡检结果分析 → 均不可用给原始相关数据，绝不编造。
  - **定向数据精准抽取**：按 checkdb 巡检结果 context 键名正则只抽取对应主题数据段（如连接 → `sessions`/`hgdb_conn_summary`），不再把全库巡检数据一股脑喂给分析模型；键名覆盖全部库型（MySQL/PG/Oracle/DM 内置 + hgdb/uxdb/db2/sqlserver/redis/mongodb/clickhouse 插件，30 组矩阵回归）。
  - 无关发现不丢弃：折叠进「其他发现」（前端默认收起可展开）；诊断结果与 AI 聊天入口同步生效。
- **修复 HGDB 等 JPype 插件库型定向分析拿不到巡检数据**
  - **根因**：插件路径巡检返回未透出 `context`，且 HGDB 走 JPype/JDBC 采集的行字典**键是 `java.lang.String` 包装对象**，子进程回传 `json.dumps` 序列化崩溃 → 兜底 `ok=False` → 定向分析拿空数据。
  - **修复**：巡检内联与插件路径均透出 `context`（`_sanitize_for_json` 递归转换，dict 键强制转原生类型）；CLI 序列化兜底错误带上异常详情，便于定位。
- **UI 打磨**
  - 智能诊断中心专家卡片：长标题最多两行显示（不再截成一行看不全）；执行顺序角标移到左下角并改亮色橙渐变；定向分析专员卡片图标/主题色；定向分析结论横幅 + 「其他发现」折叠渲染。

## v26.9.23.0 (2026-09-23)
- **受限容器环境 OpenBLAS 多线程创建被拦截，导致容器启动即崩溃（Docker 部署修复）**
  - **现象**：在国网云桌面、企业安全容器、定制 seccomp / LXC 嵌套虚拟化 / K8s 等受限容器里，用 Docker 部署 RaccoonX（DBCheck）启动即报 `OpenBLAS blas_thread_init: pthread_create failed for thread N of M: Operation not permitted`。
  - **根因**：numpy 1.26 内置的 OpenBLAS 在 `import` 阶段按宿主机 CPU 数预建 BLAS 线程池，每建一个线程都要调 `clone()` 系统调用；受限容器底层直接拒绝 `clone()`，导入即崩。该拦截**与 `ulimit` / `--privileged` 无关**——日志里 `RLIMIT_NPROC` 明明是 `65535` 也照样崩，加 `--ulimit nproc=-1` 或 `--privileged` 均无效。
  - **修复**：镜像层（`deploy/Dockerfile`）与启动入口（`web_ui.py`）在 numpy 导入前，默认将 `OPENBLAS_NUM_THREADS` / `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `NUMEXPR_NUM_THREADS` 设为 `1`，从根上让 OpenBLAS 不建线程池（单线程模式下完全不调 `clone()`）。本项目 numpy 仅用于 openpyxl / 报表等轻量数值场景，单线程几乎无性能损失；CPU 密集场景可用 `-e OPENBLAS_NUM_THREADS=4` 覆盖默认值。
  - **影响范围**：仅影响容器 / 受限 Linux 部署；Windows 直装、普通 Linux 直装不受影响。旧镜像（v26.9.20.1 及之前）需重新拉取 `jackge12345/dbcheck:v26.9.23.0`。

## v26.9.20.1 (2026-09-20)
- 锁定 `JPype1<1.6` 兼容 Java 8（避免 CI 拉到 1.7.1 在 JDK8 机器 `startJVM` 崩溃导致测试连接子进程无结果）；拆分 Oracle 测试连接为独立模块，测试连接子进程不再 import 整个 Flask 应用。

## v26.9.20.0 (2026-09-20)
- RaccoonX（浣巡）品牌升级、SQL 审计 MVP2、智能诊断中心迭代、公告 banner 系统、打赏二维码上线。

## v26.9.15.0 (2026-09-15)
- **告警邮件/Webhook 通知（重磅，678aa95）**：新增 `modules/monitor/alert_notify.py` 告警状态机，完全复用设置页既有邮件 SMTP / 企业微信/钉钉 Webhook 通知配置；**状态迁移才发送**（正常→告警、warn/crit 等级变化、告警→恢复），同一告警绝不重发；服务启动时已处于异常的实例**合并发送一封摘要邮件**（防重启刷屏且不漏报）；多实例同轮告警 SMTP 串行发送防并发拒信；通知主题一眼明确问题（`[DBCheck][宕机] 实例(地址) 错误摘要`）。修复采集快照缺 `id` 字段导致状态机空转的缺陷。
- **通知密码加密根修（678aa95）**：根治「解密邮件密码失败」——`_save_config` 整节点替换曾把首次生成的加密密钥冲掉致密文永久解不开；现显式保留密钥、配置文件原子写（tmp+os.replace）、解密路径不再生成密钥、配置持续损坏时拒绝保存（防清空其他配置节点）、失败提示记忆化只打一次且可操作。
- **监控大屏连线重构（678aa95）**：列主干与主机→实例双竖线合并为**单主干母线**（消除叠加错位），主干恒为主题色、分支短线按节点状态着色（故障只红自身支线并闪烁），流动粒子全线等间距封顶 6 颗（永不交叠）；实例卡片改用**真实数据库 logo**（contain 拟合 + emoji 回退）、错误改右上角斜三角角标（点详情看完整错误）；卡片文案 `fitText` 自适应截断防溢出（319c664）。
- **采集增强（678aa95 / a0a5fef）**：新增 MongoDB / Redis **原生采集通道**（`native_collect.py`，pymongo / redis-py）；GBase8s / DB2 / ClickHouse 补齐复制（repl）与锁等待（locks）指标 SQL；HGDB 等慢查询依赖缺失（如无 `pg_stat_statements` 扩展）按实例记忆化**静默降级**，次轮直达 fallback 不再刷错误日志；SSH 跳板信息在大屏展示。
- **数据源修复（2aea899）**：编辑数据源时库名不回填且保存误变为新增。
- **首页入口**：Hero 区新增「监控大屏」快捷按钮（主题色描边 + 呼吸绿点，9 语言 i18n）。
- **版本统一**：各源文件版本标记 v26.9.14.1 → v26.9.15.0（version.py / version.json / Dockerfile / build 脚本 / CI / login.js / login.html / skill `dbcheck` `scripts/version.py` / deploy 脚本 / release_append）。

## v26.8.20.0 (2026-08-20)
- **版本统一**：各源文件版本标记 v26.8.17.0 → v26.8.20.0（version.py / version.json / Dockerfile `VERSION.txt` / build 脚本 / CI / login.js / skill `dbcheck` `scripts/version.py` / deploy 脚本），消除版本漂移。
- **JDBC 统一连接层（重磅）**：新增 `modules/jdbc_connector.py` 统一连接层，连接测试与 8 类 JDBC 巡检全部隔离到干净子进程执行（`jdbc_test_cli` / `jdbc_inspection_cli`），16 类数据库统一 JDBC 接入（PG 系 / MySQL 系批量收口），根治 gevent 下进程内 JVM/JPype 引发的界面卡死与死锁。
- **JDBC 驱动版本选择**：`driver_registry` 支持按版本解析驱动 jar，5 个 JDBC 插件 `driver_version` 透传横向铺开，DM / GBase 接入驱动管理，修复 clickhouse / uxdb 测试路由。
- **MySQL 系巡检报告修复（d0e3950）**：InnoDB 表空间列表 + 数据库级别权限章节去行转列（改为横向单行表）；修复 MySQL 巡检 InnoDB 表空间查询失败（Unknown table，运行时按版本自适应探测 modern/legacy 表名）。
- **打包 / Docker 修正（7f84b0d）**：P0/P1 打包与 Docker 脚本修正；清理临时脚本并新增 `_tmp_*` 忽略规则（f77ceb8）。
- **详情见**：`docs/release/v26.8.20.0-release-notes.md`。

## v26.8.13.0 (2026-08-13)
- **版本统一**：各源文件版本标记 v26.8.12.1 → v26.8.13.0（version.py / version.json / Dockerfile `VERSION.txt` / build 脚本 / login.js / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / deploy 脚本 / release 说明），消除版本漂移。
- **安全加固**：SQL 编辑器强制只读（仅放行 SELECT / SHOW / EXPLAIN 等查询类命令，多语句含非只读整体拒绝 HTTP 403）+ 新增 Redis 只读命令分支（拒绝 DEL / FLUSH* / SET 等写删管理命令）（commit a7ad729）。
- **SQL Server JDBC 连接修复**：`encrypt=false` 不再附 `trustServerCertificate`，服务器强制加密时自动回退 TLS（commit 1a88ba7）。

## v26.8.11.0 (2026-08-11)
- **修复 GitHub Issue #46：MariaDB 10.3 巡检报语法错误**：MariaDB 10.3/10.4 不支持 `SHOW BINLOG STATUS`（该命令 10.5.2+ 才引入），`modules/entrypoints/main_mariadb.py` 在 `log_bin=ON` 时把 `master_status` 替换为该语句，导致执行巡检报 1064 语法错误；统一改为 `SHOW MASTER STATUS`（所有 MariaDB 版本可用，且为 `SHOW BINLOG STATUS` 的别名）。（详见 commit 87b499c）
- **版本统一**：各源文件版本标记 v26.8.10.x → v26.8.11.0（version.py / version.json / Dockerfile `VERSION.txt` / build 脚本 / login.js / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章），消除此前 `version.py`(v26.8.10.2) 与 `version.json`(v26.8.10.3) 的版本漂移。

## v26.8.10.1 (2026-08-10)
- **新增 DBCheck MCP Server（首发，Spike）**：新增 `modules/mcp_server/` 零第三方依赖包，以 JSON-RPC 2.0 over stdio 暴露 `dbcheck.list_instances` 与 `dbcheck.run_inspection` 两个 tool，可被 WorkBuddy / Codex / Claude Desktop 等 MCP 客户端直接调用；stdout 仅承载协议流（散落 print 全量重定向 stderr），响应统一 `ensure_ascii=True` 以规避 Windows 管道 cp936 解码导致的中文乱码；鉴权默认关闭，可用 `DBCHECK_MCP_REQUIRE_AUTH=1` + `DBCHECK_MCP_API_KEY` 开启。
- **首页实例下拉框为空 + 图表「ECharts未加载」修复（f00d04a）**：`initMonitor()` 在 `echarts` 未定义时直接 `return`，致其后 `loadMonitorSummary()` 永不执行、实例列表被连带清空；改为仅降级图表区并继续加载实例列表。同时 ECharts 改为本地 `/static/js/echarts.min.js` 优先、失败回退 CDN（新增 5.5.1 离线包），`loadMonitorSummary()` 抽出 `_fetchMonitorInstances()` 支持 `metrics/summary` → `datasources` 双端点回退且不再静默吞异常，`ensureMonChart()` 补 echarts 守卫。
- **`deploy/release.sh` 版本号校验修复**：正则 `^[0-9]+\.[0-9]+\.[0-9]+$` 仅接受三段版本，四段版本（如 `26.8.10.1`）会被误判为格式错误而直接退出；改为 `^[0-9]+\.[0-9]+\.[0-9]+(\.[0-9]+)?$`，与 `release.ps1` 行为对齐。
- **版本号更新**：各源文件版本标记 v26.8.9.1 → v26.8.10.1（version.py / version.json / Dockerfile / build 脚本 / CI / login.js / skill `dbcheck` `scripts/version.py` / deploy 脚本）。
- **详情见**：`docs/release/v26.8.10.1-release-notes.md`（含 WorkBuddy / Codex / Claude Desktop 三种客户端的 MCP 接入配置）。

## v26.8.9.1 (2026-08-08)
- **Web 启动控制台 Banner（cfc2d9d）**：复用 cli.py 的 DBCheck ASCII 图案（仅图案，不含菜单文字）注入 Web 启动流程，图案下方补充版本 / 版权 / 许可证信息；注入 `app.py:main()` 首行，`web_ui.py` 保持 63 行 shim 不变；含 Windows ANSI 兼容与 UnicodeEncodeError 兜底。
- **Oracle 双模板遮蔽修复（a16a29c）**：删除 `plugins/available/oracle_jdbc/sql_templates.json`（历史遗留 7 条裸 list），让 oracle 走 `template_data.json` 的 21 章 / 52 条完整模板。
- **社区版「巡检编排」菜单 404 修复（dc13149）**：原 `pro_available` 被规则引擎探测误判为 True，致社区版显示 flow 菜单且 `/flow` 仅专业版注册而 404；改为 `pro_available=bool(is_pro())` 仅门控 flow，新增 `rules_available` 门控规则引擎，社区版规则引擎 UI 不受影响。
- **版本号更新**：各源文件版本标记 v26.8.8.1 → v26.8.9.1（version.py / version.json / Dockerfile / build 脚本 / CI / login.js / skill `dbcheck` `scripts/version.py` / deploy 脚本）。

## v26.8.8.1 (2026-08-08)
- **定时巡检入口路径错位（`24e126f`）**：`run.py` 以 `PROJECT_ROOT` 作根去加载 `main_xxx.py`，但入口脚本实际在 `modules/entrypoints/`，导致定时任务加载失败（`#43`/`#44`）；新增 `ENTRYPOINT_DIR` 并全量改用，12 个 `run_*` 一并修正。
- **定时巡检报告为空（`bfaa817`）**：各 `run_*` 以空 context 调 `saveDoc.contextsave()` 仅生成空壳 docx；改为统一 `data.generate_report(ofile, inspector_name)` 真实渲染（含误判为已正确的 `run_yashandb`，本次补齐）。
- **补充分发 6 库 + 3 元组解包（`8448aa8`）**：`scheduler.py` 原只分发 6 种内置库，MariaDB/OceanBase/IvorySQL/YashanDB/GBASE/KingbaseES 报「不支持」；补全 6 个分支，并将 `report_file, _ =` 改为 `report_file, *_ =` 修复 `too many values to unpack`。
- **支持插件类型 + 统一报告落盘（`3d30c13`）**：重构为 `runner_map`（13 键）+ `_run_plugin_inspection()`（discover_plugins→按 db_type 匹配已启用插件→main_class 实例化→connect/collect_data/generate_report）；插件类型报告由 `history/<db_type>/` 统一改落 `paths.REPORTS_DIR`（`data/reports`），新增渲染失败兜底断言。
- **深色主题可读性（`a5f1761`）**：`web_templates/index.html` 定时巡检任务卡片 4 处颜色改为 `color: var(--text)`，深色模式下文字/按钮可辨。
- **版本号更新**：各源文件版本标记 v26.8.7.1 → v26.8.8.1（version.py / version.json / Dockerfile / build 脚本 / CI / login.js）。
- **详情见**：`docs/release/v26.8.8.1-release-notes.md`。

## v26.8.7.1 (2026-08-07)
- **版本号更新**：各源文件版本标记 → v26.8.7.1（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / Dockerfile `VERSION.txt` / `scripts/build.sh` + `scripts/build-multiarch.sh` / CHANGELOG 顶段）；顺带修正此前 `version.py (v26.8.3.1)` 与 `version.json (v26.8.6.1)` 不一致造成的版本漂移。
- **修复用户中心改密双重哈希 (`2c13a9d`)**：`change_password()` 先 `bcrypt` 一次、`user_service.update_user()` 内部再 `bcrypt` 一次，库内存 `bcrypt(bcrypt(pw))`，登录只单次校验 → 新旧密码均无法登录；改为传明文交由 service 层统一单次哈希。
- **修复 SQL Server(JDBC) 路由 (`4ff35a8`)**：显式 `connection_mode='jdbc'` 在 JDBC 环境不可用时静默穿透到 pyodbc 兜底（报 `unixODBC Can't open lib 'SQL Server'`）；改为显式 jdbc 直接报具体原因、`auto` 仍 JDBC 优先→ODBC 兜底，`sqlserver_jdbc` 缺省一律按 jdbc；`main_sqlserver_dual._PROJECT_ROOT` 改走 `paths.PROJECT_ROOT` 并新增 `jdbc_unavailable_reason()`；`main_sqlserver.py` 零修改。
- **补齐 KingbaseES 默认基线 (`51a6bdd`)**：`_builtin_default_baselines()` 新增 `kingbase` 段（13 条，复用 PostgreSQL 基线）；新增 `ensure_missing_db_type_baselines()` 按 db_type 计数>0 整段跳过、纯增量零重置，老库启动自动补齐且不影响自定义基线。
- **`.db_key` 迁移至 `data/` (`d7754ff`)**：`paths.DB_KEY_PATH` 锚定 `DATA_DIR/.db_key`（原 `PROJECT_ROOT/.db_key` 在 frozen 下重装会丢密钥）；新增 `DB_KEY_PATH_LEGACY`，`instance_manager._get_fernet()` 首次启动 `shutil.copy2` 幂等迁移且保留旧文件，历史密码可继续解密。
- **修复巡检配置库路径与密码解密运行时错误 (`4540dee`)**：`inspection.db` frozen 下 `unable to open database file`（统一 `paths.INSPECTION_DB` + 确保父目录 + legacy 迁移）；`._decrypt_pwd` 失败返空串而非密文，新增 `get_all_instances_decrypted()` 供 `metrics_collector`/`monitor/engine` 用明文密码，修复首页实时监控 Oracle JDBC `ORA-01005`/`ORA-28000` 无数据。
- **插件模板/基线种子兼容 (`21ffd36`)**：loader 同时识别 `sql_templates.json`/`template_data.json` 与 `baselines.json`/`baseline_data.json`；新增 `seed_enabled_plugins_data()` 启动时幂等播种，修复打包后 `data/` 为空导致 5 个 JDBC 插件模板缺失。
- **其他 (`d4b6940`)**：修复 `web_templates/index.html` 结果展示相关问题（2 行）。
- **详情见**：`docs/release/v26.8.7.1-release-notes.md`。

## v26.8.3.1 (2026-08-03)
- **版本号更新**：各源文件版本标记 v26.8.2.2 → v26.8.3.1（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / Dockerfile `VERSION.txt` / `scripts/build.sh` + `scripts/build-multiarch.sh` / CHANGELOG 顶段）。

## v26.8.2.2 (2026-08-02)
- **版本号更新**：各源文件版本标记 v26.8.2.1 → v26.8.2.2（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / Dockerfile `VERSION.txt` / `scripts/build.sh` + `scripts/build-multiarch.sh` / CHANGELOG 顶段）。
- **巡检报告**：隐藏风险表的「修复建议 SQL」列（保留数据仅移除渲染，含 Oracle 引擎镜像），AI 诊断章新增免责声明「鉴于 AI 分析可能存在错误，请仔细确认 AI 给出的分析结果」（9 语言）。
- **AI 诊断**：修复 `_call_openai` 静默吞错（HTTP 200 带 error / 空 choices / 空 content 改为显式抛错），失败时向 Web 错误卡与 Word 第 8 章展示真实原因；修正 Web 端陈旧的「请检查 Ollama 服务状态」提示为覆盖在线模型 + Ollama 的准确文案（9 语言）。

## v26.8.2.1 (2026-08-02)
- **版本号更新**：各源文件版本标记 v26.8.1.1 → v26.8.2.1（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / Dockerfile `VERSION.txt` / CHANGELOG 顶段）。

## v26.8.1.1 (2026-08-01)
- **版本号更新**：各源文件版本标记 v26.7.30.1 → v26.8.1.1（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / Dockerfile `VERSION.txt` / CHANGELOG 顶段）。

## v26.7.30.1 (2026-07-30)
- **版本统一**：各源文件版本标记 v26.7.29.2 → v26.7.30.1（version.py / version.json / skill `dbcheck` `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段），官网（website 分支）同步更新至 v26.7.30.1（index.html meta/og 描述、hero 版本徽章、新增 website `version.json`）。
- **VI 视觉升级与登录页重设计**：整体配色由藏青→科技绿改为藏青→浅蓝（绿色仅作点缀）；SVG 图标系统替代 Font Awesome；官网 hero 区突出 IP 吉祥物浣熊；Web UI 登录页重写为左右分栏布局（品牌区吉祥物 + 玻璃拟态登录卡片）并接入 9 语言 i18n 切换；侧边栏/登录页 logo 去白底并放大。

## v26.7.29.2 (2026-07-29)
- **修复容灾备份（DR）模块镜像依赖缺失**：`requirements-docker.txt` 补回 `requests` 与 `croniter` 两个 DR 模块的硬依赖，修复因镜像 venv 缺包导致 DR 蓝图被静默吞掉、`POST /api/dr/plans` 报 405（前端保存备份计划失败）的问题。
- **版本统一**：各源文件版本标记 v26.7.29.1 → v26.7.29.2（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）。

## v26.7.29.1 (2026-07-29)
- **新增瀚高 HGDB 巡检（JDBC）**：新增 `plugins/available/hgdb_jdbc` 巡检插件（PostgreSQL 14.20 内核，JDBC 接入，默认端口 5866，默认库 highgo，复用 PG 模板与规则引擎），数据库类型 19 → 20；新增 `pro/rules/builtin/hgdb.yaml`（12 条风险规则），SQL 编辑器 psycopg2 路径接入 HGDB（列库 / 列表视图 / 执行 SQL）；中英文 README 补充 HGDB 支持说明、内置插件表与巡检覆盖表。
- **优炫 UXDB 规则引擎生效修复**：`uxdb_jdbc` 的 `collect_data` 接入 `analyze_with_plugins('uxdb', context)`，使既有 `uxdb.yaml` 规则在巡检时真正触发（此前规则存在但不触发）。
- **版本统一**：各源文件版本标记 v26.7.28.1 → v26.7.29.1（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段），官网（website 分支）同步更新至 v26.7.29.1。

## v26.7.28.1 (2026-07-28)
- **版本统一**：各源文件版本标记 v26.7.26.1 → v26.7.28.1（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）
- **智能诊断能力下沉社区版**：智能诊断中心、诊断历史、eBPF 内核级监控由专业版下沉至社区版免费提供（多专员协作诊断、诊断结论落库溯源、块设备 IO/CPU 内核级归因）
- **新增优炫数据库（UXDB）巡检**：新增 `plugins/available/uxdb_jdbc` 巡检插件（PostgreSQL 兼容系，JDBC 接入，默认端口 33060，复用 PG 模板与规则引擎），数据库类型 18 → 19
- **其它优化**：首页实例分布图重设计（左侧自定义图例 + 右侧独立圆环）、菜单与权限配置 `menu.flow` 国际化补全、浅色主题打磨、9 语言 i18n 对齐、社区版全面开源（Apache-2.0 + 强化署名）、CI license-header 校验与 GitHub Actions 运行环境升级至 Node 24

## v26.7.26.1 (2026-07-26)
- **版本统一**：各源文件版本标记 v26.7.24.0 → v26.7.26.1（version.py / version.json / Dockerfile / README + README_zh 章节 / CHANGELOG 条目）；官网（website 分支）同步更新至 v26.7.26.1。
- **新增 ClickHouse 巡检支持**：新增 `plugins/available/clickhouse_jdbc` 巡检插件（JPype1 + clickhouse-jdbc 驱动，默认端口 8123），覆盖库/表/对象查询与 SQL 在线执行；新增 `pro/rules/builtin/clickhouse.yaml`（15 条风险规则）与基线配置（9 项参数），复用 `pro.rule_engine` 智能风险分析，支持一键修复 SQL；SQL 编辑器支持 ClickHouse 语法高亮与执行。数据库类型 17 → 18，巡检规则 300+（含 ClickHouse 15 条）。

## v26.7.24.0 (2026-07-24)
- **版本号统一**：各源文件版本标识 v26.7.21.1 → v26.7.24.0（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）
- **新增 Redis 单机与集群巡检**：新增 `plugins/available/redis` 与 `redis-cluster` 巡检插件（采集 11+ 章节、集群 seed-node 自动发现、规则引擎 `redis.yaml`/`redis-cluster.yaml`、智能分析 + AI 诊断接入），详见公众号文章《DBCheck v26.7.24.0：新增 Redis 单机与集群巡检，KV 版图正式补齐》

## v26.7.21.1 (2026-07-19)
- **版本号统一**：各源文件版本标识 v26.7.19.1 → v26.7.21.1（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）
- **合并 main → professional（MongoDB 完整功能）**：将 main 分支的 MongoDB 巡检全链路合并至 professional 分支
  - **插件接入钩子**：`pro/metrics_collector.py`（mongodb 计数器 + `_connect` 分支 + `_collect_mongodb`）、`index_health.py`（`analyze_mongodb_indexes`）、`slow_query_analyzer.py`（`MongoDBSlowQueryAnalyzer`）、`inspection_engine.py`（db_type 名称映射 + `MONGO_SECTION_TITLES` + `baseline_results` 白名单修复）、`pro/instance_manager.py`（MongoDB 专用连接配置列）、`web_ui.py`（路由/表单/logo/`smart_analyze` 透传）、`web_templates/index.html`（菜单/表单/NoSQL 徽章）、`i18n`（MongoDB 文案）、`builtin_registry.json`（mongodb 注册）、`requirements.txt`（`pymongo>=4.6`）
  - **插件资产**：`plugins/available/mongodb` 整体升级为社区版（含 80 条 mongodb.yaml 规则）、`pro/rules/builtin/mongodb.yaml`、`templates/mongodb_wordtemplates_v1.0.docx`、`scripts/mongo-test-standalone.*`、`analyzer.py` 新增 `smart_analyze_mongodb`
  - **intelligence/ 专有模块与其它 db_type 逻辑完整保留**

## v26.7.17.1 (2026-07-17)
- **版本号统一**：各源文件版本标识 v26.7.15.1 → v26.7.17.1（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）
- **合并 main → professional**：将 main 分支的容灾备份模块、NOTICE 合规声明、OceanBase 巡检全链路合并至 professional 分支
  - **容灾备份模块**：基于 autobackup 引擎的定时备份与调度（MySQL/MariaDB/PostgreSQL/文件），含 Cron 调度、保留天数清理、Webhook 通知、健康度评分
  - **OceanBase 巡检全链路**：新增 `main_oceanbase.py` 巡检实现、oceanbase.yaml 规则、Word 模板、监控扩展、UI 全链路支持（dbIcons/dbLogos/portMap/userMap + compat_tag）
  - **规则引擎修复**：`eval(tree)` 替换为 `compile(tree) + eval(code)` 安全求值；新增 `_safe_eval_param()` 参数表达式安全求值
  - **监控扩展**：`pro/metrics_collector.py` 追加 oceanbase 注册与 `_collect_oceanbase()` 方法
- **NOTICE 合规声明**：新增 NOTICE 文件，声明 vendored autobackup 引擎的 MIT 许可

## v26.7.15.1 (2026-07-15)
- **版本号统一**：各源文件版本标识 v26.7.13.1 → v26.7.15.1（version.py / version.json / Dockerfile / skill `dbcheck` `_meta` + `_skillhub_meta` + `scripts/version.py` / README + README_zh 徽章 / CHANGELOG 顶段）
- **专业版 README 更新**：新增「专业版专属能力」详节与「社区版 vs 专业版 · 核心能力对比」表；标题/简介校正为 Professional / Commercial 以匹配专有版性质
- 同步 main 的 MariaDB 原生巡检支持、插件双类型模型（巡检/规则）、插件市场 UI 优化与巡检结果页修复（详见 main 分支发版说明）

## v26.7.13.1 (2026-07-13)
- **同步 main 分支通用修复至 professional**：
  - 修复 `web_ui.py` 巡检目标识别中嵌套引号 f-string 在 Python ≤3.11 下的 SyntaxError
  - 修复打包后 RBAC 初始化失败 `no such table: um_user`（RBAC 库路径改为单层 `dirname(__file__)`，与 `db_manager` 一致；spec `data_dirs` 增加 `db` 目录随包）
  - 清理 PyInstaller `hiddenimports` 无效/错误条目：`flask_cors`、`dmpython`、`python_docx`(保留 `docx`)、`click._bashcomplete`、`defusedxml`、`gevent.wsgi`/`gevent.http`；`runtime-hook-gevent.py` 移除 gevent 1.4+ 已删除子模块导入（哑弹）
  - `yasdb` 驱动改为可选懒加载（缺失时友好报错，不再 `sys.exit` 终止 web 进程）；`monitor_engine.py` 监控路径 `import yasdb` 加 `try/except ImportError` 保护
  - `.gitignore` 增加 `templates/` Word 模板白名单，模板文件纳入版本库
- 同步 main 的 MariaDB / 双类型支持与多项修复（详见下记历史版本说明）

## v26.7.11.1 (2026-07-11)

### 🐛 修复
- **#28 AI 诊断测试连接 500**：主分支（main）「AI 诊断设置」页面点「测试连接」报 500（`TypeError: _probe_openai_model() missing 3 required positional arguments`）。根因为 `@app.route('/api/test_openai')` 装饰器误挂在辅助函数 `_probe_openai_model` 上，移除误挂装饰器后恢复正常
- **实时慢查询 / 活跃连接监控数据源下拉框空**：移植 professional 分支已有的占位逻辑，下拉框不再空白
- **#29 添加 Oracle 数据源 DPY-3015**：扩展 oracledb thin→thick 回退判定（命中 `DPY-3015`），自动切 thick 模式（Oracle Instant Client）
- **#26 插件市场安装 Oracle JDBC 插件回滚**：修复 `load_plugin()` 未将插件目录加入 `sys.path`，改用 `load_plugin_with_error()` 透出真实异常

### 🔧 工程
- 版本号同步：各源文件版本标识 v26.7.11.1 → v26.7.13.1

## v26.7.8.1 (2026-07-08)
- **Oracle (JDBC) 插件路由修正**：`oracle_jdbc` 类型数据源的实时监控改为统一走插件 JDBC 连接（JPype + ojdbc8.jar），彻底不再走 python `oracledb`，避免 Oracle 11g 在无 Oracle 客户端环境下连接失败；监控深采逻辑 `_collect_oracle()` 原样复用（插件 `JdbcConnectionWrapper` 为 DB-API 2.0 兼容）
- **jdbc_url 全链路打通**：前端添加数据源 / 巡检表单新增 `jdbc_url` 输入框；后端测试连接与保存路由补齐 `jdbc_url` 透传；`DatabaseInstance` 新增 `jdbc_url` 字段并落库；插件 `get_connection()` / `test_connection()` 支持完整 JDBC URL（EZConnect / TNS 描述符 / TCPS 原样直连）
- **默认端口修复**：`oracle_jdbc` 插件默认端口由误用的 3306 修正为 1521（plugin.json + api_v1 映射），默认用户 system
- **文案修正**：服务名 / SID 输入框占位提示由"留空则使用 SID"改为"填写服务名或 SID"

## v2.10.0 (2026-07-07)
- 新增「实时监控采集器」：采集器随 Web 进程启动，基于 APScheduler 每 30s 采集一次
- 通用探针：对所有数据库类型做 TCP 连通探测，输出可用性 + 响应延迟
- 深采指标：MySQL/TiDB、PostgreSQL/PG/Kingbase、Oracle、达梦 DM8、SQL Server 采集连接数、QPS/TPS、复制延迟等；计数器型指标自动差分算速率
- 实时推送：通过 flask-socketio 的 `metrics` 事件（room=monitor）推流，前端「实时监控」区 ECharts 实时刷新
- 存储：新增 `metrics_snapshot` 时序表（SQLite），按实例环形裁剪最近 2000 个快照
- 健壮性：连接超时 3s、单实例连续失败断路器退避、单指标采集失败不影响整体循环

### 🐛 修复 (2026-07-08)

- **采集器连接修复**：修复 `mask_password=True` 导致采集器用脱敏密码（`****`）连不上库的问题，改为 `False` 使用真实密码
- **SQL Server / Oracle (JDBC) 深采**：补充 pyodbc 连接分支、新增 `_collect_sqlserver`（会话状态、性能计数器、IO 统计），SQL Server 现在可采集连接数 / 吞吐 / 延迟等深采指标；Oracle (JDBC) 深采分支连通
- **首页监控图表**：
  - `multi()` 扫描全部历史快照键名（不再只看首快照），修复切换实例后吞吐/连接数图表为空
  - 时间轴只显示 `HH:mm`，图例置顶滚动避免与坐标轴重叠
  - 合并 resize 监听器并加防抖 + `requestAnimationFrame`，修复窗口缩放后布局错乱
  - 修复 `innerHTML` 覆盖 canvas 导致切实例失效，改用 ECharts `title` + 污染检测自动重建容器
  - `setOption` 使用 `notMerge:true`，避免切换实例残留旧数据
- **非深采实例空图优化**：不支持深采（或深采临时失败）的实例，原空白图表改为展示「端口可用性」时间线（可达/不可达）与「连通性诊断」仪表盘（可用率 + 真实失败原因），页面不再留白

## v2.9.0 (2026-07-07)

### 🚀 可视化大屏升级（健康态势大屏）

#### ✨ 新增功能
- **健康态势大屏（ECharts 真实数据）**：首页新增「🩺 健康态势大屏」，引入 ECharts 5.5.1，四张真实数据图表
  - 综合健康评分仪表盘（global health score）
  - 风险等级分布环图（critical / high / medium / low / healthy）
  - 健康评分趋势线（近 30 天，来自 `instance_trend` 真实聚合）
  - 实例健康矩阵（各实例最新巡检，按风险等级着色）
- 首页「健康评分」卡片简化为紧凑摘要（分数 + 等级 + 风险标签 + 实例数），与下方大屏主视觉分工、去重
- 主题色自适应：图表颜色读取 CSS 变量，自动适配深/浅色主题；ECharts 未加载时优雅降级提示

#### 🔧 后端
- `/api/pro/dashboard` 移除假数据（随机分类模拟），改为返回真实趋势（`trend`）与实例矩阵（`instances`）

#### 📝 工程
- 版本升级至 v2.9.0

---

## v2.8.2 (2026-07-07)

### 🚀 DM8 离线存储检查增强

#### ✨ 新增功能
- **数据块损坏分析（零侵权）**：基于通用二进制信号识别可疑坏块——全零页（ZERO_PAGE）、整页单一字节异常填充（CONSTANT_FILL）、文件末页不足页大小（TRUNCATED）；不读取任何 DM8 页头私有偏移，规避 GPL 协议风险
  - 坏块自动归属表空间（复用 dm.ctl 解析结果）
  - 输出损坏页清单：数据文件、物理页号、文件偏移、损坏类型、所属表空间
  - 损坏率统计（全零 / 异常填充 / 截断占比）
- **报告落盘 reports 目录**：DM8 离线检查 Word 报告生成至 `reports/`，纳入统一报告列表管理
- **Web UI 查看坏块**：结果页新增「数据块损坏」标签页，展示坏块统计卡片与清单表

#### 📝 文档
- 中英文 README 新增 DM8 离线存储检查功能说明

---

## v2.8.1 (2026-07-06)

### 🚀 DM8 离线存储检查（新增模块）

#### ✨ 新增功能
- **DM8 离线存储健康检查**：数据库实例无需启动即可检查达梦 DM8 存储健康
  - 本地检查 + 通过 SSH 远程检查（paramiko）
  - 8 步流水线：验证目录 → 发现文件 → 检测页大小 → 分析数据文件 → 解析控制文件 → 交叉校验 → 检查 SYSTEM.DBF → 目录级诊断
  - 独立实现，不使用第三方逆向代码，零协议风险
  - 生成 Word 格式报告（含本机 / SSH 模式及连接信息）

#### 🐛 修复
- 修复侧边栏导航项不显示问题（菜单权限系统隐藏未注册菜单）

---

## v2.8.0 (2026-07-03)

### 🚀 插件体系重构（Phase 1：插件完全独立）

#### ✨ 新增功能
- **插件生命周期管理**：新增 `on_install()` 和 `on_uninstall()` 生命周期方法
  - 插件安装时自动初始化模板、基线、规则引擎等数据
  - 插件卸载时自动清理所有关联数据（模板、基线、规则）
  - 支持插件完全独立，不依赖平台初始化逻辑
- **插件数据独立存储**：
  - 插件自带 `template_data.json`（巡检模板数据）
  - 插件自带 `baseline_data.json`（基线配置数据）
  - 插件自带规则引擎文件（如 `oracle_jdbc.yaml`）
- **插件卸载数据清理**：
  - 支持 `plugin.json` 配置 `cleanup` 字段，指定卸载时清理的数据库类型和数据类型
  - 自动删除插件创建的预置模板（`is_preset=1`，需 `force=True`）
  - 自动删除插件创建的基线配置

#### 🔧 技术改进
- 插件基类（`InspectionPlugin`）新增 `on_install(db_path)` 和 `on_uninstall(db_path)` 方法
- 插件市场（`PluginMarket`）安装/卸载时自动调用生命周期方法
- 插件配置支持 `cleanup` 配置段，定义卸载清理规则

---

### ✨ 新增数据库插件

#### MongoDB 插件
- 支持 MongoDB 4.0+ 数据库连接和巡检
- 基于 PyMongo 驱动
- 提供基础巡检模板（连接状态、数据库状态、慢查询等）

#### Oracle JDBC 插件
- 支持 Oracle 11g/12c/19c/21c+ 实例
- 基于 JDBC (JPype) 连接，数据驱动运行模式
- **完整移植 Oracle 11g 巡检模板**：
  - 21 个巡检章节（数据库概况、实例状态、表空间、内存、进程、锁等待、AWR、备份、安全等）
  - 58 个 SQL 查询
  - 11 条基线配置
  - 完整规则引擎文件（`oracle_jdbc.yaml`）
- 显示名称优化：改为 "Oracle (JDBC)"，避免与原 Oracle 插件混淆

---

### 🐛 修复问题

#### 插件系统
- 修复插件安装后模板和基线数据未创建问题
  - 修复 `sql_templates.json` 格式错误（改为正确数组格式）
  - 修复 `json` 模块未导入问题
  - 修复 `on_install()` 不幂等问题（重复调用不再创建重复数据）
- 修复卸载插件后模板未删除问题
  - 修复 `delete_template()` 默认不删除 `is_preset=1` 模板（传入 `force=True`）
  - 修复卸载时插件实例可能不在内存中的问题（改为读取 `plugin.json` 的 `cleanup` 配置）
- 修复插件显示名称重复问题（Oracle 与原 Oracle 11g 冲突）

#### 数据库
- 修复数据库文件路径问题（根目录出现 `inspection.db`，应为 `data/inspection.db`）
- 更新 `.gitignore`，忽略根目录的 `inspection.db`

---

### 📚 文档和代码质量

#### 文档整理
- 创建 `docs/` 目录，按功能分类存放开发文档：
  - `docs/design/` - 设计文档
  - `docs/release/` - 版本发布记录
  - `docs/plugin/` - 插件开发文档
  - `docs/deploy/` - 部署文档
  - `docs/install/` - 安装文档
- 移动根目录的开发文档（除 `README.md` 和 `CHANGELOG.md`）

#### 代码清理
- 删除临时调试脚本（`__pycache__`、`.pyc` 文件、probe 脚本等）
- 删除无用的临时测试/调试/修复脚本
- 提交 JDBC 驱动文件（`drivers/ojdbc6.jar`、`drivers/ojdbc8.jar`）

---

### 🔧 优化改进
- 插件市场交互优化：安装插件后自动初始化数据，卸载后自动清理数据
- 国际化优化：新增 `oracle_jdbc` 显示名称和描述（`i18n/zh.py`）
- 版本号更新：`version.json` 更新为 `v2.8.0`

---

## v2.6.3 (2026-06-24)

### Phase 1：流式输出 + Markdown 渲染（基础设施）

#### 🐛 修复问题
- 修复 Ollama 流式读取问题（`resp.read(1)` 逐字节读取不可靠 → 改为 `resp.read(4096)` 缓冲读取）
- 修复空 chunk 发送到前端问题（Ollama 中间状态帧 `response: ""` 不再发送）
- 修复 `index.html` 中 7 处 JS 语法错误（正则 `<` `>` 改用 `new RegExp()` 避免 HTML 解析器误判）
- 增加流式 fallback 逻辑：流式返回空内容时，自动用非流式模式重试
- 新增调试日志（`[AI Stream]` 前缀），方便定位前后端问题）

#### ✨ 新增功能
- AI 聊天 Markdown 渲染正常（加粗、代码块、标题、列表、链接、表格、水平分割线）
- SSE 流式输出正常（`start → chunk → done`）
- Thinking... 提示：等待 AI 回复时显示 "💭 Thinking..."
- 思考过程展示：qwen3 模型的 thinking 字段实时推送到前端，可折叠查看

### Phase 2：多轮对话优化（会话历史持久化 + LLM 摘要）

#### ✨ 新增功能
- **会话历史持久化**：聊天历史保存到 `pro.db` 的 `chat_history` 表，Flask 重启不丢失
- **懒加载**：`_get_chat_session()` 优先内存，缺失时从 DB 加载
- **LLM 摘要**：历史超过 20 条时，自动用 LLM 摘要旧消息，节省 token
- **DB 同步**：清空会话时同时删除 DB 记录，保持一致性

#### 🔧 优化改进
- `_add_to_history()` 同时写入内存和 DB，保证一致性
- `_summarize_history_if_needed()` 保留最近 6 条原文 + 摘要，平衡上下文完整性和 token 消耗

### Phase 3：AI 智能意图识别 + 巡检深度集成

#### ✨ 新增功能
- **自动意图分类**：AI 自动识别用户消息是「问答」还是「巡检」，无需手动切换模式
  - 关键词匹配（巡检/检查/诊断/连接数/锁等待/慢查询...）→ 走巡检
  - LLM fallback 分类（关键词未命中时调用 LLM 判断）
- **巡检直接执行**：
  - 解析用户自然语言 → 匹配数据源 → 执行简单查询或启动全库巡检
  - 简单查询（连接数/锁等待/慢查询）：直接返回结果，通过 SSE 展示
  - 全库巡检：启动后台任务，前端轮询进度
  - 多数据源时弹出选择按钮让用户确认
- **SSE 新事件类型**：`inspect_result`（查询结果）、`inspect_start`（任务启动）、`inspect_ask`（需选数据源）

#### 🔧 Markdown 渲染增强
- 新增 `####` 四级标题渲染
- 新增 `---` / `***` / `___` 水平分割线渲染
- 新增 `| col | col |` 表格渲染
- 加粗正则优化（避免误匹配斜体）

---

## v2.6.2 (2026-06-23)

### 插件系统核心功能

#### ✨ 新增功能
- 插件注册表（`plugin_registry.json`）+ 插件元数据（`plugin.json`）
- 插件安装 / 卸载 / 启用 / 禁用 / 配置
- Web UI 插件管理页面（`/plugin-manager`）
- 插件与巡检引擎解耦，支持独立开发和分发

#### 🔧 优化改进
- 插件市场交互（浏览、安装、更新）
- 插件依赖检查和冲突检测

---

## v2.6.1 (2026-06-20)

### AI 聊天基础功能

#### ✨ 新增功能
- AI 聊天侧边栏（可折叠）
- 支持 Ollama 本地 LLM（qwen3 等）
- 支持 OpenAI 兼容的远程 API
- 会话历史（内存，重启丢失）

---

## v2.6.0 (2026-06-18)

### 首个公开版本

#### ✨ 新增功能
- Web UI（Flask + Jinja2 + Bootstrap 5）
- 多数据库支持（MySQL/PostgreSQL/Oracle/SQL Server/TiDB/DM8/GBase 8s 等）
- 巡检模板管理
- SQL 编辑器
- 巡检任务调度
- 报告生成（HTML/PDF）
- 驱动下载和 ODBC 检测
