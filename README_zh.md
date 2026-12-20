# 🦝 RaccoonX

![RaccoonX Logo](assets/web/dbcheck_logo_info.png)

### 开源智能数据库巡检与运维平台

> **RaccoonX** 是一个开源、跨平台的数据库巡检与运维平台，面向 DBA、数据库工程师、DevOps 团队与基础设施团队。
>
> 项目**原名 DBCheck**。

[![Version](https://img.shields.io/badge/Version-v26.12.20.0-blue.svg)](https://github.com/fiyo/DBCheck/releases/latest)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)]()
[![AI](https://img.shields.io/badge/AI-Ollama%20%7C%20OpenAI-orange.svg)]()
[![RAG](https://img.shields.io/badge/RAG-知识库-red.svg)]()
[![WebUI](https://img.shields.io/badge/WebUI-Flask-success.svg)]()
[![Docker Pulls](https://img.shields.io/docker/pulls/jackge12345/dbcheck?style=flat-square\&label=Docker%20Pulls\&cacheSeconds=300)](https://hub.docker.com/r/jackge12345/dbcheck)
[![GitHub Stars](https://img.shields.io/github/stars/fiyo/DBCheck?style=flat-square\&label=Stars)](https://github.com/fiyo/DBCheck/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/fiyo/DBCheck?style=flat-square\&label=Forks)](https://github.com/fiyo/DBCheck/network/members)

* 🗄️ **22 种数据库**
* 🔍 **839 条巡检规则**
* 🤖 **AI 辅助诊断**
* 🔌 **可扩展插件架构**
* 📜 **Apache License 2.0**

如果 RaccoonX 对你有帮助，欢迎给仓库点一个 ⭐。

一个 Star 能让更多数据库工程师发现这个项目，也是支持独立开源项目最简单的方式。

---

## 🌐 项目链接

* **官网：** https://raccoonx.cn/
* **GitHub：** https://github.com/fiyo/DBCheck
* **Docker Hub：** https://hub.docker.com/r/jackge12345/dbcheck
* **English：** [README.md](./README.md)
* **中文：** [README_zh.md](./README_zh.md)
* **Issues：** https://github.com/fiyo/DBCheck/issues
* **Discussions：** https://github.com/fiyo/DBCheck/discussions
* **更新日志 / 版本发布：** [CHANGELOG.md](./CHANGELOG.md) · [所有版本](https://github.com/fiyo/DBCheck/releases)

---

# 🖼️ 界面预览

**首页 · 实时监控**

<img src="snapshot/home-monitor.png" alt="RaccoonX 首页与实时监控" width="1000" />

**监控大屏 · 数字孪生园区**

<img src="snapshot/digital-twin.jpg" alt="RaccoonX 监控大屏数字孪生园区" width="1000" />

---

# 🦝 为什么选择 RaccoonX？

数据库环境正变得越来越复杂。

一套典型的生产环境可能同时包含：

* MySQL
* PostgreSQL
* Oracle
* SQL Server
* 达梦 DM8
* TiDB
* OceanBase
* Redis
* MongoDB
* ClickHouse
* 以及更多其它数据库系统。

传统的数据库巡检往往依赖手工执行 SQL 脚本、检查操作系统资源、截图留存、分析慢 SQL，再人工撰写巡检报告。

RaccoonX 希望把这些工作整合到一个开源平台里。

### RaccoonX 帮助你：

```text
连接
   ↓
巡检
   ↓
采集
   ↓
分析
   ↓
识别风险
   ↓
生成报告
   ↓
跟踪变化
   ↓
AI 辅助诊断
```

它既可以作为独立的数据库巡检工具使用，也可以融入更完整的数据库运维工作流。

---

# 📊 项目里程碑

RaccoonX 前身是 **DBCheck**，在持续开发与社区反馈中不断演进。

| 里程碑             |         现状 |
| ------------------ | -------------: |
| GitHub Stars       |       **180+** |
| GitHub Forks       |        **60+** |
| 数据库类型             |        **22** |
| 巡检规则               |       **839** |
| 界面语言               |          **9** |
| 开源协议               | **Apache 2.0** |

Docker 镜像拉取量变动频繁，只由顶部徽标实时展示，不在此写死；它代表镜像拉取次数，不应解读为独立用户数或安装数。

### ⭐ 帮我们到达下一个里程碑

如果你用过 RaccoonX、测试过它、从它学到过东西，或者单纯觉得这个项目有意思：

**给它一个 Star。**

```text
每一次 Docker Pull
        ↓
     持续构建
        ↓
   ⭐ Star RaccoonX
```

---

# ✨ 功能一览

| 功能                         | 说明                                                                 |
| ---------------------------- | -------------------------------------------------------------------- |
| 🗄️ 数据源管理                 | 统一管理数据库实例，支持分组、批量巡检、CSV 导入导出                     |
| 📋 数据库巡检                 | 22 种数据库类型、839 条巡检规则，自动生成 Word 报告                     |
| 🔌 插件系统                   | 独立的插件生命周期、插件数据、模板、基线与规则                        |
| 🔍 慢查询分析                 | 执行计划、I/O 模式、锁等待与 AI 辅助分析                              |
| 🔒 锁诊断                     | 阻塞链、死锁、长事务与处置建议                                        |
| 📊 索引健康                   | 缺失、冗余与长期未使用索引分析                                        |
| ⚙️ 配置基线                   | 将数据库参数与可配置的推荐值对比                                      |
| 📈 历史趋势                   | 多轮巡检历史、趋势与前后对比                                          |
| 🤖 AI 诊断                    | 本地 Ollama 或兼容云端 API 的 AI 辅助分析                             |
| 💬 AI 对话巡检                | 以自然语言与巡检系统交互                                              |
| 🧰 MCP Server                | 暴露 12 个工具（9 只读 + 3 写类待审批）给 Claude / Cursor 等 MCP 客户端 |
| 📡 实时监控                   | 连接、延迟、吞吐与可用性监控                                          |
| 🖥️ 服务器巡检                | CPU、内存、磁盘、网络、服务与进程                                     |
| 🔗 分享报告                   | 生成免登录即可查看的报告链接                                          |
| ⏰ 定时任务                   | 基于 Cron 的巡检调度，支持邮件/Webhook 通知                           |
| 📚 RAG 知识库                 | 上传运维文档，用于 AI 辅助诊断                                        |
| 📊 Oracle AWR 分析            | 解析 Oracle AWR HTML 报告并生成结构化报告                             |
| 💿 DM8 离线存储检查           | 无需启动数据库即可分析 DM8 数据文件                                   |
| 📝 SQL 编辑器                 | 交互式 SQL 编辑器，语法高亮与执行历史                                 |
| 🖥️ 远程终端                  | 基于 SSH 的终端，多标签页与全屏模式                                   |
| 📊 监控大屏                   | 实例矩阵、拓扑、数字孪生三档画布，连接/慢查询/容量按库型自适应下钻       |
| 🏙️ 数字孪生 3D 园区          | 33 个库型园区、离线 Three.js 渲染、主题联动配色、避让标签与悬停指标       |
| 🧠 智能诊断中心               | 多专家协同诊断、迭代重规划与 Reviewer 结论把关                         |
| 🧩 工作流编排                 | 可视化编排巡检动作（DAG），内置市场模板一键复用                         |
| 🛡️ 信创合规评估               | 按库型信创属性评估合规率，输出待替换清单与替代映射                       |
| 🌐 数字孪生快照               | 实例拓扑快照、配置漂移检测、容量与健康分历史回放                         |
| 📏 智能基线                   | 跨实例配置漂移检测与容量预测（Fleet 视角）                              |
| ✍️ SQL 审核与写操作工单       | 写 SQL 审计状态机 + 审批放行（WriteGate），读自动/写审批/全审计           |
| 💾 容灾备份                   | 数据库/文件的定时备份，含保留清理与健康跟踪                           |
| 🌍 多语言界面                 | 简体中文、English、繁體中文、日本語、한국어、Español、Français、Deutsch、Русский |

---

# 🗄️ 支持的数据库

RaccoonX 目前支持 **22 种数据库与数据系统**。

| 数据库        | 驱动                    | 默认端口 | 说明                       |
| ------------- | ----------------------- | -----------: | -------------------------- |
| MySQL         | pymysql                 |         3306 | 5.6 / 5.7 / 8.0+           |
| MariaDB       | pymysql                 |         3306 | 10.3+                      |
| PostgreSQL    | psycopg2                |         5432 | 10+                        |
| Oracle        | oracledb / JPype1 + ojdbc |       1521 | 11g R2 / 12c / 19c / 21c+, 原生或 JDBC 连接 |
| SQL Server    | pyodbc / JDBC           |         1433 | 2012+, 原生或 JDBC        |
| 达梦 DM8      | dmpython                |         5236 | 国产数据库                 |
| TiDB          | pymysql                 |         4000 | MySQL 协议                 |
| IvorySQL      | psycopg2                |         5333 | PostgreSQL 兼容            |
| 崖山 YashanDB | yashandb                |         1688 | Oracle 兼容                |
| 人大金仓 KingbaseES | psycopg2          |        54321 | PostgreSQL 兼容            |
| 南大通用 GBase 8s | JDBC                |         9088 | JDK + JDBC                 |
| 优炫 UXDB     | JDBC                    |        33060 | PostgreSQL 兼容            |
| 瀚高 HGDB     | JDBC                    |         5866 | PostgreSQL 兼容            |
| Vastbase G100 | JDBC                    |         5432 | 海量数据库，openGauss 内核 |
| HaloDB        | JDBC                    |         5432 | 羲和数据，PG/Oracle 双兼容 |
| 南大通用 GBase 8a | JDBC                |         5258 | 列存数据仓库               |
| MongoDB       | pymongo                 |        27017 | 4.0+                       |
| DB2 LUW       | JDBC                    |        50000 | 11.5+ / 12.x               |
| OceanBase     | pymysql                 |         2881 | MySQL 租户                 |
| TDSQL-C MySQL | pymysql                 |         3306 | MySQL 兼容                 |
| Redis         | redis-py                |         6379 | 3.0+, 单机与集群           |
| ClickHouse    | JDBC                    |         8123 | 21.8+                      |

> **Oracle JDBC**
>
> Oracle JDBC 是基于 JPype 与 Oracle JDBC 驱动的独立插件，适合无法安装 Oracle Instant Client 的环境。

---

# 🚀 快速开始

## 🐳 Docker — 推荐

Docker 是启动 RaccoonX 最简单的方式。**推荐使用 docker compose**：在 Docker 部署方式里，它是唯一支持在页面点「自动升级」即可完成版本更新的方式，且一次把数据卷、网络、达梦库路径和升级边车全部配好。

> 下载**压缩包 / 二进制包**部署同样支持页面「一键升级」（非 Docker 环境的原生升级方式，无需边车）；本节只说明 Docker 场景下的差异。

### 推荐：docker compose（支持在线自动升级）

**有源码仓库**：在仓库 `deploy/` 目录执行：

```bash
cd deploy
docker compose pull && docker compose up -d
```

> 不想 `cd` 也可以在仓库根目录执行：`docker compose -f deploy/docker-compose.yml pull && docker compose -f deploy/docker-compose.yml up -d`。

**没有源码（只下载了镜像 / 二进制包）**：把下面这份 `docker-compose.yml` 保存到任意空目录，在该目录执行 `docker compose pull && docker compose up -d` 即可。这是去掉了 `build:` 段的「纯镜像版」——只从 Docker Hub 拉镜像，不需要源码、`Dockerfile` 或 `sidecar/` 目录，功能与仓库版完全一致（同样支持页面「自动升级」）。

<details>
<summary>📄 展开完整 docker-compose.yml（点开后复制）</summary>

```yaml
services:
  dbcheck:
    image: jackge12345/dbcheck:latest
    container_name: dbcheck
    restart: unless-stopped
    ports:
      - "5003:5003"
    volumes:
      - dbcheck_data:/app/data
      - dbcheck_pro_data:/app/data/pro_data
      - dbcheck_reports:/app/data/reports
      - dbcheck_upgrade_bridge:/bridge
    environment:
      - TZ=Asia/Shanghai
      - FLASK_ENV=production
      - PYTHONUNBUFFERED=1
      - DBCHECK_IN_DOCKER=1
      - DBCHECK_UPGRADE_MODE=sidecar
      - OPENBLAS_NUM_THREADS=1
      - OMP_NUM_THREADS=1
      - MKL_NUM_THREADS=1
      - NUMEXPR_NUM_THREADS=1
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:5003/api/v1/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 30s
    labels:
      - com.raccoonx.dbcheck.target=1
    networks:
      - dbcheck_net

  upgrader:
    image: jackge12345/dbcheck-upgrader:latest
    container_name: dbcheck-upgrader
    restart: unless-stopped
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - dbcheck_upgrade_bridge:/bridge:rw
    environment:
      - TZ=Asia/Shanghai
      - PYTHONUNBUFFERED=1
      - DBCHECK_TARGET_CONTAINER=dbcheck
      - DBCHECK_IMAGE=jackge12345/dbcheck:latest
      - DBCHECK_UPGRADE_BRIDGE=/bridge
      - DBCHECK_SIDECAR_PULL_TIMEOUT=1800
      - DBCHECK_SIDECAR_BACKUP=1
      - DBCHECK_SIDECAR_KEEP_BACKUPS=3
    read_only: true
    tmpfs:
      - /tmp:size=16m
    depends_on:
      - dbcheck
    networks:
      - dbcheck_net

volumes:
  dbcheck_data:
  dbcheck_pro_data:
  dbcheck_reports:
  dbcheck_upgrade_bridge:

networks:
  dbcheck_net:
    driver: bridge
```

</details>

> 想固定版本：把上面 `image:` 里的 `latest` 换成带 `v` 的版本号（如 `v26.12.20.0`），两个服务都要改（`upgrader` 的 tag 同理）。固定版本后 sidecar 会一直用该版本，不再随 `latest` 升级——想持续用页面「自动升级」就保持 `latest`。

> **无需先手动 `docker pull`**：`docker compose pull` 会自动拉取主镜像和 `dbcheck-upgrader` 边车镜像。发版记录里那条单独的 `docker pull jackge12345/dbcheck:latest`（或 `docker pull ghcr.io/fiyo/dbcheck:latest`）是多余的——尤其 ghcr 那条，compose 用的是 Docker Hub 镜像 `jackge12345/dbcheck:latest`，拉 ghcr 对 compose 启动无效。直接执行上面的 compose 命令即可。

这一条命令已包含原先需要手写的全部参数，**无需再加** `-p 5003:5003`、`-v`、`-e LD_LIBRARY_PATH=...`：

| 原来手写 | compose 是否已配好 |
| --- | --- |
| `-p 5003:5003` | ✅ `ports: ["5003:5003"]` |
| `-v dbcheck_data:/app/data` | ✅ 三个具名卷 `dbcheck_data` / `dbcheck_pro_data` / `dbcheck_reports` 全部持久化 |
| `-e LD_LIBRARY_PATH=...` | ✅ 镜像 entrypoint 自动设置（含 dmPython 与 dmssl 两个目录，达梦 DM8 开箱即用） |
| 手动停容器换镜像 | ✅ 额外拉起 `dbcheck-upgrader` 边车，页面点「自动升级」即可备份、拉新镜像、复用原配置重建，数据不丢 |

> 镜像 tag 带 `v` 前缀（如 `v26.12.20.0`）；下文的 `latest` 由发版 CI 在打 tag 时自动更新，无需手改。

打开：

```text
http://localhost:5003
```

默认账号为 `admin`，密码为 `admin123`（首次登录后请及时修改密码）。

### 只用镜像、不用 compose？

如果确实要用单独的 `docker run`（**这种方式用不了在线自动升级**，只能按页面里的手动指引操作），请务必挂载全部三个数据卷，且镜像 tag 带 `v` 前缀：

```bash
docker pull jackge12345/dbcheck:v26.12.20.0
docker run -d -p 5003:5003 --name dbcheck \
  -v dbcheck_data:/app/data \
  -v dbcheck_pro_data:/app/data/pro_data \
  -v dbcheck_reports:/app/data/reports \
  jackge12345/dbcheck:v26.12.20.0
```

> 不带 `v` 的 tag（如 `26.12.20.0`）不存在，会导致 `docker pull` 失败；GHCR 地址 `ghcr.io/fiyo/dbcheck:v26.12.20.0` 同样可用。达梦 DM8 的 `LD_LIBRARY_PATH` 已由镜像内置，无需手动传 `-e`。

> **GBase 8s**
>
> Docker 镜像已内置所需的 JDK 与 JDBC 驱动，通过镜像运行 GBase 8s 无需额外安装驱动。

### 🐧 麒麟 / ARM64 信创服务器部署

官方镜像为**多架构镜像**（`linux/amd64` + `linux/arm64`），`docker pull` 会自动按服务器架构选择对应版本，
`uname -m` 返回 `aarch64` 的麒麟服务器（鲲鹏 920 / 飞腾 S2500、S5000C）**开箱即用**。

镜像自带用户态运行库（Debian 12 / glibc 2.36），与宿主机的 glibc 版本相互隔离，
宿主只需满足**内核 ≥ 4.x**（银河麒麟 V10 SP3 为 4.19.90，完全满足）。

```bash
uname -m                                      # 期望 aarch64
cd deploy && docker compose pull && docker compose up -d   # 推荐，多架构自动选 arm64，且支持在线自动升级
```

如需固定版本（tag **带 `v` 前缀**，版本号见 Releases 页），编辑 `deploy/docker-compose.yml` 把 `image:` 的 `latest` 换成 `v26.12.20.0` 再 `docker compose up -d`；或单独拉镜像：

```bash
docker pull jackge12345/dbcheck:v26.12.20.0
```

> **请使用带 `v` 的固定版本号 tag**
>
> 当前镜像已是原生多架构（`linux/amd64` + `linux/arm64`），`latest` 开箱即用。若拉取报 `no matching manifest for linux/arm64`，用带 `v` 的固定版本号重试即可。

**arm64 环境下的驱动差异**

| 数据库 | arm64 | 说明 |
| ------ | :---: | ---- |
| MySQL / MariaDB / TiDB / OceanBase / TDSQL-C | ✅ | 纯 Python 驱动，架构无关 |
| PostgreSQL 系（IvorySQL、Kingbase、UXDB、瀚高 HGDB、Vastbase、HaloDB） | ✅ | psycopg2 架构无关 |
| DM8 达梦 | ✅ | 容器内走纯 Java JDBC 驱动，无需原生客户端 |
| 崖山 YashanDB | ✅ | 驱动为纯 Python wheel（`py3-none-any`） |
| MongoDB / Redis / ClickHouse | ✅ | 架构无关 |
| SQL Server | ⚠️ | 需自行安装 msodbcsql18（镜像内仅有 unixodbc 驱动管理器） |
| Oracle | ⚠️ | thick 模式依赖 x86_64 Instant Client，arm64 不可用；thin 模式与 oracle_jdbc 路径可用 |
| GBase 8s | ⚠️ | 原生 Python 驱动需 GBase SDK，arm64 建议走 JDBC 方式 |

> **麒麟 / ARM64 服务器请按架构选安装方式**
>
> Linux 二进制包提供 **x86_64 与 aarch64 两个架构**，均在 `manylinux_2_28` 系列容器内构建，需 glibc ≥ 2.28；按 `uname -m` 选包：
>
> - `x86_64` → `RaccoonX-Linux-x86_64-*.tar.gz`（银河麒麟 V10 SP3 x86_64 版）
> - `aarch64` → `RaccoonX-Linux-aarch64-*.tar.gz`（鲲鹏 920 / 飞腾、麒麟 V10 arm64 版）
>
> 解压后执行 `bash start.sh`。glibc 2.17 的旧系统（CentOS 7 等）仍只能用上方 Docker 多架构镜像；Oracle thick / GBase 原生驱动仅提供 x86_64 版本。
> 切勿在更高 glibc 的机器上自行编译后拷到麒麟运行，会报 `GLIBC_2.34 not found`。

---

# 💻 源码安装

## 环境要求

* Python 3.10+
* Git
* 各数据库对应的 Python 驱动
* 按需安装额外的 JDBC / ODBC 依赖

克隆仓库：

```bash
git clone https://github.com/fiyo/DBCheck.git
cd DBCheck
```

安装依赖：

```bash
pip install -r deploy/requirements.txt
```

启动 Web UI：

```bash
python web_ui.py
```

打开：

```text
http://localhost:5003
```

---

## CLI 模式

中文界面：

```bash
python -m entrypoints.cli
```

英文界面：

```bash
python -m entrypoints.cli --lang en
```

Web 界面：

```bash
python web_ui.py
```

---

# 🔍 数据库巡检

RaccoonX 提供配置驱动的数据库巡检。

巡检引擎采集数据库元数据、配置、性能信息、资源使用与安全相关信息，并依据巡检规则进行评估。

典型流程：

```text
数据库
   │
   ├── 连接
   │
   ├── 元数据
   │
   ├── 配置
   │
   ├── 性能
   │
   ├── 会话
   │
   ├── 锁
   │
   ├── 存储
   │
   ├── 安全
   │
   └── SQL
          ↓
     巡检引擎
          ↓
     风险分析
          ↓
      优化建议
          ↓
     Word 报告
```

---

# 📋 巡检覆盖

RaccoonX 内置各数据库专属的巡检模板。

典型巡检维度包括：

| 维度         | 覆盖内容                                        |
| ----------------- | ----------------------------------------------- |
| 基本信息     | 版本、实例、数据库信息                          |
| 会话         | 活跃会话与连接使用情况                          |
| 内存         | 内存配置与利用率                                |
| 存储         | 表空间、文件与容量                              |
| 配置         | 重要数据库参数                                  |
| 安全         | 用户、权限与安全配置                            |
| SQL          | Top SQL 与慢查询                                |
| 锁           | 阻塞会话与锁等待                                |
| 复制         | 支持场景下的复制 / Data Guard 状态              |
| 备份         | 备份就绪度与相关配置                            |
| 统计信息     | 对象与优化器统计                                |
| 性能         | 数据库性能指标                                  |
| 可用性       | 数据库与服务状态                                |

具体覆盖范围因数据库类型而异。

---

# 📊 Word 巡检报告

RaccoonX 可以自动生成结构化的 Word 巡检报告。

典型的 Oracle 报告包含：

| 章节         | 内容                                                                     |
| ------------ | ------------------------------------------------------------------------ |
| 封面         | 数据库名、版本、主机、巡检人与时间戳                                     |
| 第 1 章      | OS 主机信息                                                              |
| 第 2 章      | 数据库基本信息                                                           |
| 第 3 章      | 表空间                                                                   |
| 第 4 章      | SGA / PGA                                                                |
| 第 5 章      | 关键参数                                                                 |
| 第 6–19 章   | Undo、Redo、归档、DG、RAC、ASM、会话、性能、安全等                       |
| 第 20 章     | 风险与建议                                                               |
| 第 21 章     | AI 诊断建议                                                              |
| 第 22 章     | 报告说明                                                                 |

报告章节可通过 Web UI 自由配置。

---

# ⚠️ 智能风险分析

RaccoonX 依据可配置的巡检规则评估采集到的信息。

一条风险项可以包含：

* 风险描述
* 当前值
* 推荐值
* 风险等级
* 相关 SQL
* 建议操作
* 可执行的修复 SQL（如适用）

示例流程：

```text
发现风险
     ↓
理解风险
     ↓
查看建议
     ↓
审查 SQL
     ↓
确认
     ↓
执行修复
```

以下危险操作：

```text
DELETE
DROP
TRUNCATE
```

需要二次确认。

所有执行操作均有日志记录。

> 风险建议仅供参考。执行前请结合实际生产架构、负载与业务需求自行评估变更。

---

# 🐢 慢查询深度分析

RaccoonX 可以从多个维度分析慢 SQL 或高代价 SQL。

分析内容可包括：

* SQL 文本
* 执行计划
* 执行时长
* CPU 占用
* I/O 行为
* 锁等待
* 索引使用
* 执行频率
* 资源消耗
* 历史信息
* AI 辅助诊断

目标是把 SQL 症状与数据库及系统层面的证据关联起来，而不是只盯着 SQL 文本。

---

# 🔒 锁与阻塞诊断

锁分析提供如下信息：

* 阻塞会话
* 被阻塞会话
* 阻塞链
* 锁等待
* 长事务
* 死锁统计
* 会话关系
* 建议处置动作

对于支持的数据库，可以直接从风险分析界面生成处置 SQL。

---

# 📊 索引健康分析

RaccoonX 分析索引相关状况，包括：

* 可能缺失的索引
* 冗余索引
* 长期未使用的索引
* 索引统计信息
* 索引相关的 SQL 性能问题

应用任何变更前，请结合实际负载特征审阅建议。

---

# ⚙️ 配置基线

RaccoonX 提供可配置的基线管理。

通过 Web UI 可以定义：

* 推荐值
* 阈值
* 合规规则
* 数据库专属配置
* 巡检规则

示例覆盖：

```text
MySQL
PostgreSQL
Oracle
SQL Server
DM8
TiDB
YashanDB
KingbaseES
GBase 8s
MongoDB
ClickHouse
```

基线引擎将数据库实际参数与配置的推荐值进行对比。

---

# 📈 历史趋势分析

巡检结果可以在本地留存，并进行多轮对比分析。

历史分析可以呈现：

* 资源趋势
* 配置变化
* 风险变化
* 性能变化
* 前后对比
* 风险随时间的演化

从而实现从：

```text
一次性巡检
```

到：

```text
数据库健康持续跟踪
```

的转变。

---

# 📡 实时监控

Web UI 为支持的数据库类型提供实时监控。

典型指标包括：

* 响应延迟
* QPS / TPS
* 活跃连接数
* 总连接数
* 运行中会话数
* 可用性
* 慢查询
* 活跃连接热力图

监控大屏会根据各数据库类型的能力自动适配。

对于不支持深度指标采集的数据库类型，RaccoonX 可以提供 TCP 层连通性信息，包括：

* 可达 / 不可达时间线
* 可用率
* 认证失败
* 端口不可达
* 断路器状态
* 不支持深采状态

---

# 🖥️ 监控大屏与数字孪生

全屏大屏入口为 **`/monitor-screen`**，提供三档可切换画布：

| 画布 | 展示内容 |
| ---- | -------- |
| 实例矩阵 | 紧凑状态网格，列数与每屏容量按可用宽度动态计算，支持下钻连接、慢查询与容量 |
| 拓扑视图 | 真实数据库 Logo 卡片、单主干母线、按节点状态着色的分支与流动粒子 |
| 数字孪生 | 内置离线 **Three.js r128**（MIT）渲染的 3D 园区，不依赖外部网络 |

画布选择会保存在浏览器中，下次打开大屏仍停留在上次使用的模式。默认视角为全景基准的 0.8 倍，首屏更饱满；滚轮仍可拉远查看全景。

### 数字孪生 3D 园区

* **33 个独立园区** —— 每种数据库类型一个园区，外加 Redis 与 Redis Cluster；`halodb` 与 `highgo` 各自独立，建筑形态随库型区分。
* **园区布局** —— 正交路网、贴地园区铭牌、沿墙绿化与中央 RaccoonX 数据核心；无实例的园区保留默认地面与预留基座，活跃实例向核心附近集中。
* **清晰标签** —— 数据源标签改为屏幕空间 DOM 立牌，按真实 DOM 矩形做碰撞避让与密度控制，不再遮挡建筑；悬停信息卡展示类型、名称、IP、端口、状态、QPS、活动连接、表空间与 QPS 趋势线。
* **主题联动** —— 园区、路网、文字与铭牌跟随大屏十套主题，浅色主题自动切换深色文字。
* **自适应布局** —— 同侧辅助面板全部折叠时该侧栏收缩为 46px 图标栏、矩阵自动扩展；侧栏过渡结束后同步重绘 3D 画布，避免画布停在中间宽度。

数字孪生画布与大屏其余部分共用同一套数据源分组与访问权限。

---

# 🔥 慢查询与连接热力图

监控界面提供热力图可视化：

* 慢查询
* 活跃连接
* 时间分布
* 连接活动

自动刷新间隔可在以下范围配置：

```text
5s – 60s
```

同时支持 CSV 导出。

---

# 🤖 AI 智能诊断

RaccoonX 支持 AI 辅助数据库诊断。

AI 层可以分析巡检结果并给出：

* 风险解释
* 可能的根因
* 优化建议
* SQL 分析
* 配置建议
* 运维建议

## 基于 Ollama 的本地 AI

对于要求数据库信息不出内网的环境：

```bash
ollama pull qwen3:30b
ollama pull nomic-embed-text
```

然后启动 RaccoonX：

```bash
python web_ui.py
```

在「AI 设置」页面配置 AI 后端。

### 支持的 AI 后端

| 后端       | 说明                         |
| ---------- | ---------------------------- |
| `ollama`   | 本地 AI 部署                 |
| `openai`   | OpenAI 兼容云端 API          |
| `disabled` | 关闭 AI                      |

使用 Ollama 时，巡检数据可以完全保留在本地环境。

> AI 生成的建议在生产环境应用前，应由合格的数据库工程师审阅。

---

# 💬 AI 对话巡检

RaccoonX 在 Web UI 中内置了 AI 交互面板。

无需逐个手动翻阅巡检选项，用户可以用自然语言与巡检流程交互。

例如：

```text
看看连接使用率最高的数据库有哪些。

分析一下这个实例的慢 SQL。

风险最高的配置项有哪些？

解释一下这个数据库为什么 I/O 这么高。

对比本次巡检与上次巡检的差异。
```

可用能力取决于所配置的数据库与 AI 后端。

---

# 📚 RAG 知识库

RaccoonX 内置本地知识库能力。

支持的文档类型包括：

* PDF
* Word
* Markdown
* TXT

文档可被向量化，并在 AI 诊断时检索引用。

典型流程：

```text
上传文档
        ↓
向量化
        ↓
知识检索
        ↓
数据库巡检
        ↓
AI 诊断
        ↓
结合上下文的建议
```

企业可以把数据库巡检数据与自己的运维文档、规范结合起来。

---

# 🔌 插件架构

RaccoonX 采用可扩展的插件架构。

插件可以独立管理自己的：

* 生命周期
* 元数据
* 巡检模板
* 基线
* 规则
* 插件数据

典型插件结构：

```text
plugins/available/your_plugin/
├── plugin.json
├── main_plugin.py
├── template_data.json
├── baseline_data.json
└── rules/
```

插件可以通过 Web UI 安装、启用、禁用与卸载。

---

## 内置插件

| 插件          | 数据库                        | 说明                                                 |
| ------------- | ----------------------------- | ---------------------------------------------------- |
| MongoDB       | MongoDB 4.0+                  | 连接状态、数据库统计、慢查询                         |
| Oracle JDBC   | Oracle 11g / 12c / 19c / 21c+ | 基于 JDBC 的 Oracle 巡检                             |
| DB2 JDBC      | DB2 LUW 11.5+ / 12.x          | JDBC 巡检与系统目录分析                              |
| Redis         | Redis 3.0+                    | 内存、客户端、持久化、复制、安全                     |
| Redis 集群    | Redis Cluster                 | 拓扑、槽位、节点与故障转移                           |
| UXDB JDBC     | UXDB 2.x                      | PostgreSQL 兼容巡检                                  |
| HGDB JDBC     | HGDB V9                       | PostgreSQL 兼容巡检                                  |
| TDSQL-C MySQL | TDSQL-C                       | MySQL 兼容巡检                                       |

插件开发文档：

```text
docs/plugin/
```

---

# 🖥️ 服务器巡检

服务器巡检独立于数据库巡检。

可采集：

* CPU
* 内存
* 磁盘
* 网络
* 进程
* 服务
* 系统资源

可以单独生成服务器巡检报告。

这样在排障时可以将数据库与操作系统信息放在一起综合考量。

---

# 🖥️ 远程终端

RaccoonX 内置基于 SSH 的远程终端。

支持的功能包括：

* 密码认证
* SSH 密钥认证
* 多终端标签页
* 全屏模式

当数据库诊断需要检查底层主机时非常实用。

---

# 🔗 分享报告

巡检报告可以通过生成的链接分享。

支持的能力包括：

* 一键分享
* 免登录查看
* 权限隔离
* 访问计数
* 随时删除

示例：

```text
/share/<share_id>
```

---

# ⏰ 定时巡检

RaccoonX 支持基于 Cron 表达式的定时巡检任务。

常见调度包括：

```text
每天
工作日
每周
每月
自定义 Cron
```

巡检完成后，可通过以下方式发送通知：

* 邮件
* Webhook
* 企业微信
* 钉钉
* 自定义 JSON Webhook

Word 巡检报告可作为邮件附件发送。

---

# 💾 容灾备份

RaccoonX 内置容灾备份模块。

支持的备份对象包括：

* MySQL
* MariaDB
* PostgreSQL
* 文件

功能包括：

* 定时备份
* Cron 调度
* 保留期清理
* 备份历史
* 备份健康评分
* 一键恢复点
* Webhook 通知
* 邮件通知

数据库密码使用 Fernet 加密存储，并在 API 响应中脱敏。

---

# 📊 Oracle AWR 分析

Oracle AWR HTML 报告可以上传到 RaccoonX。

系统可以解析关键性能信息并生成结构化的 Word 分析报告。

也可以开启 AI 辅助分析。

典型流程：

```text
Oracle AWR HTML
       ↓
上传
       ↓
解析
       ↓
分析
       ↓
生成报告
       ↓
AI 辅助诊断
```

---

# 💿 DM8 离线存储检查

RaccoonX 支持在数据库实例未启动的情况下进行 DM8 存储巡检。

可直接检查：

```text
.DBF
dm.ctl
```

支持的模式：

* 本地目录
* 远程 SSH 服务器

存储扫描器可以基于二进制特征识别可疑数据块。

例如：

```text
ZERO_PAGE（全零页）
CONSTANT_FILL（单一字节填充）
TRUNCATED（文件截断）
```

检出的数据块按以下维度报告：

* 物理页号
* 文件偏移
* 表空间

也可以生成结构化的 Word 报告。

---

# 📝 SQL 编辑器

RaccoonX 在 Web UI 中内置了交互式 SQL 编辑器。

功能包括：

* SQL 语法高亮
* 数据库对象浏览
* 结果表格
* 执行历史
* 友好的错误提示

编辑器支持已配置驱动与插件所覆盖的数据库类型。

---

# 🌍 多语言支持

RaccoonX 目前支持：

1. 中文
2. English
3. 繁體中文
4. 日本語
5. 한국어
6. Español
7. Français
8. Deutsch
9. Русский

切换语言的方式：

* Web UI 语言选择器
* CLI 参数

示例：

```bash
python -m entrypoints.cli --lang en
```

本地化覆盖范围：

* 界面文字
* 菜单
* 报告
* AI 诊断标签

RaccoonX 同时支持：

* 深色主题
* 浅色主题

---

# 🔌 REST API

RaccoonX 提供用于自动化与集成的 REST API。

通过 API Key 认证，可以将 RaccoonX 集成到：

* CI/CD
* 监控平台
* 自动化系统
* 内部运维平台

## 健康检查

```bash
curl http://localhost:5003/api/v1/health
```

## 触发巡检

```bash
curl -X POST http://localhost:5003/api/v1/inspect \
  -H "X-API-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "db_type": "mysql",
    "host": "192.168.1.100",
    "port": 3306,
    "user": "root",
    "password": "****"
  }'
```

## 异步巡检

```bash
curl -X POST http://localhost:5003/api/v1/inspect \
  -H "X-API-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "db_type": "oracle",
    "host": "192.168.1.200",
    "service_name": "ORCL",
    "user": "system",
    "password": "****",
    "mode": "async"
  }'
```

## API 端点

| 端点                        | 方法 | 说明       |
| --------------------------- | ---- | ---------- |
| `/api/v1/health`            | GET  | 健康检查   |
| `/api/v1/inspect`           | POST | 触发巡检   |
| `/api/v1/inspect/{task_id}` | GET  | 查询任务结果 |
| `/api/v1/inspects`          | GET  | 近期任务列表 |
| `/share/<share_id>`         | GET  | 查看分享报告 |

生产环境建议使用 nginx 等反向代理，并定期轮换 API Key。

---

# 🧰 MCP Server

RaccoonX 内置一个符合 **Model Context Protocol（MCP）** 的服务端，把巡检能力直接交给 Claude、Cursor、Codex 等支持 MCP 的客户端。

好处很直接：AI 不用你再手工贴 SQL 结果、截图、复制报告，它可以自己列出你的数据源、跑一轮巡检、看阻塞链、查索引健康，再给出结论。

## 启动

```bash
python -m modules.mcp_server
```

默认使用 **stdio 传输**（本地受信模式），由 MCP 客户端负责拉起进程，无需开放端口。

## 客户端配置

Claude Desktop / Cursor 等客户端的 `mcpServers` 配置：

```json
{
  "mcpServers": {
    "dbcheck": {
      "command": "python",
      "args": ["-m", "modules.mcp_server"],
      "cwd": "/path/to/DBCheck"
    }
  }
}
```

## 可用工具（12 个：9 只读 + 3 写类）

| 工具                          | 说明                                        |
| ----------------------------- | ------------------------------------------- |
| `dbcheck.list_instances`      | 列出当前用户可见的数据源（密码一律剔除）       |
| `dbcheck.run_inspection`      | 对指定数据源触发一轮巡检并返回结论             |
| `dbcheck.slow_queries`        | Top 慢查询、执行计划与 AI 优化建议             |
| `dbcheck.lock_tree`           | 阻塞链、死锁与长事务树                        |
| `dbcheck.index_health`        | 缺失、冗余与长期未使用索引                    |
| `dbcheck.baseline_check`      | 参数与配置基线比对                            |
| `dbcheck.ai_diagnose`         | 对目标实例做综合 AI 诊断                      |
| `dbcheck.nl2sql`              | 自然语言转 SQL（经 Chat2DB 上游 MCP 桥接）     |
| `dbcheck.bicqa_ask`           | 基于 BIC-QA 知识库的数据库问答                 |
| `dbcheck.kill_session`        | **写类**。终止阻塞会话 —— 只返回待审批工单，不直接执行 |
| `dbcheck.apply_index`         | **写类**。创建/重建索引 —— 待审批工单，可用 `DROP INDEX` 回滚 |
| `dbcheck.execute_sql`         | **写类**。执行任意 SQL —— 命中阻断规则即拦截，否则待审批后受控执行 |

> **写操作绝不通过 MCP 直接执行**
>
> 三个写类工具都不直接连库执行：调用时把动作转成 SQL 提交到与 Web UI 完全相同的 SQL 审核状态机
> （WriteGate：**读自动 / 写审批 / 全审计**）。返回 `APPROVAL_REQUIRED` + 任务号；
> 命中阻断规则的语句返回 `BLOCKED_BY_RULE`，连审批队列都不进。
> **MCP 客户端无法指定审批人** —— 审批与执行只能在 Web UI 完成，AI 无法绕过审批直接改库。

工具内部复用与 Web UI 相同的用户可见性校验与审计日志，权限模型保持一致：普通用户通过 MCP 只能看到自己能看的数据源。

---

# 📦 打包分发

RaccoonX 可以使用 PyInstaller 打包为独立可执行文件。

## Windows

```bash
rd /s /q build dist __pycache__
pyinstaller dbcheck.spec
cd dist
dbcheck.exe
```

## Linux

```bash
pyinstaller build/dbcheck_linux.spec
cd dist
./dbcheck
```

---

# 💾 运行时数据目录与升级

运行时数据（数据源配置、用户与权限、加密密钥、巡检与监控历史、报告、定时任务、用户自定义阈值等）统一落在 `data/`，与程序本体分离，覆盖式升级不会清零：

| 形态 | 默认数据目录 |
| --- | --- |
| Windows / macOS 打包版 | exe 同级 `data/` |
| Docker | 镜像内 `/app/data`（建议挂载卷） |
| 源码运行 | 项目根 `data/` |

用 `DBCHECK_DATA_DIR` 可显式指定数据位置，**两种写法都支持**（避免把卷直接挂到 `/app/data` 时被追加成 `/app/data/data`）：

```bash
# 指向数据根 → 数据目录 = <根>/data
export DBCHECK_DATA_DIR=/srv/raccoonx

# 直接指向数据目录（目录名为 data，或目录内已有运行时数据文件）→ 不再追加 /data
export DBCHECK_DATA_DIR=/srv/raccoonx/data
```

打包版首次启动会幂等迁移旧位置遗留的数据：优先 exe 同级 `data/`，其次分发包内部 `<exe>/_internal/data`；两处并存时，SLA 在线率、故障事件与大屏趋势采样按主键去重合并，旧库保留为 `*.migrated_bak`，迁移标记 `.monitor_legacy_migration.json` 保证不重复统计。WAL sidecar 与阈值配置一并保留。回归脚本见 `scripts/verify_pr97_monitor_history_migration.py` 与 `scripts/verify_issue66_frozen_data_dir.py`。

---

# 🧩 环境要求速查

| 数据库                             | Python 驱动         | 额外依赖                   |
| ---------------------------------- | ------------------- | -------------------------- |
| MySQL / TiDB                       | pymysql             | —                          |
| PostgreSQL / IvorySQL / KingbaseES | psycopg2-binary     | —                          |
| Oracle                             | oracledb            | 无需 Instant Client        |
| SQL Server                         | pyodbc              | ODBC Driver 17             |
| DM8                                | dmpython            | DM8 客户端库               |
| YashanDB                           | yashandb            | —                          |
| GBase 8s                           | jaydebeapi + JPype1 | JDK + JDBC 驱动            |
| Oracle JDBC                        | JPype1 + ojdbc      | JDK + ojdbc                |
| MongoDB                            | pymongo             | —                          |
| DB2 LUW                            | JPype1 + db2jcc4    | JDK + db2jcc4.jar          |
| OceanBase                          | pymysql             | —                          |
| Redis / Redis 集群                 | redis-py            | —                          |
| ClickHouse                         | JDBC                | JDK + JDBC 驱动            |

---

# 🌐 反向代理与子路径部署

RaccoonX 可以部署在 `https://your.domain/raccoonx/` 这类子路径下，无需改动任何 Flask 路由。

**推荐：直接在平台内配置，无需环境变量**。进入「在线更新 → 离线升级与部署指引 → 反向代理子路径部署」，填入前缀（如 `/raccoonx`）并保存，页面会给出与当前前缀完全匹配的 Nginx 配置示例，一键复制即可。保存后即时生效、无需重启；仅当 Nginx 传递 `X-Forwarded-Prefix` 且值与配置一致时启用子路径，直连 `http://<主机>:5003` 仍按根路径工作，两者互不影响。

如需固定前缀或覆盖平台配置，可改用环境变量（需重启）：

```bash
export DBCHECK_CONTEXT_PATH=/raccoonx
./dbcheck.exe
```

环境变量优先于平台配置，同时兼容 `APPLICATION_ROOT` 与 `SCRIPT_NAME`；`DBCHECK_CONTEXT_PATH=/` 可强制回到根路径，是误配后的逃生通道。未设置任何环境变量时，也可设 `DBCHECK_TRUST_XFP=1` 直接信任 `X-Forwarded-Prefix` 头。

Nginx 配置示例（带完整注释的版本见 [`docs/nginx/raccoonx-subpath.conf`](./docs/nginx/raccoonx-subpath.conf)）：

```nginx
server {
    listen 443 ssl http2;
    server_name your.domain;

    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    client_max_body_size 100m;

    location = /raccoonx { return 301 /raccoonx/; }

    # 结尾的 "/" 会在转发前剥掉 /raccoonx，后端仍按 /api/...、/static/... 收到请求
    location /raccoonx/ {
        proxy_pass http://127.0.0.1:5003/;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /raccoonx;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }

    # Socket.IO 必须单独配置 location 并传递 Upgrade 头
    location /raccoonx/socket.io/ {
        proxy_pass http://127.0.0.1:5003/socket.io/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade    $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /raccoonx;
        proxy_read_timeout 3600s;
    }
}
```

`proxy_pass` 结尾的斜杠是关键：没有它，后端会收到 `/raccoonx/api/...` 并返回 404。前端引导脚本会为根相对路径的 `fetch`、`EventSource`、`XMLHttpRequest`、`window.open` 与 Socket.IO 自动补上前缀。平台内配置（按头匹配）模式下 Session Cookie 的 Path 保持默认 `/`；使用环境变量固定前缀时则同步设为该前缀。未配置上下文路径时，根路径 `/` 直连行为保持原样。

---

# ❓ FAQ

### 部分巡检章节为空？

各数据库类型的巡检覆盖范围不同。

RaccoonX 使用数据库专属模板，并在部分指标不可用时通过优雅降级机制处理。

---

### 连接失败，应该检查什么？

检查：

1. 数据库网络可达性
2. 防火墙规则
3. 数据库监听 / 服务状态
4. 用户名与密码
5. 用户权限
6. 数据库专属连接参数

---

### GBase 8s 报 "Driver not found"。

使用 Docker 镜像时，所需的 JDK 与 JDBC 驱动已内置。

源码安装时，请检查 JDBC 驱动与 JDK 配置。

---

### AI 诊断不工作。

检查：

```bash
ollama serve
```

并确认所选模型已下载：

```bash
ollama pull qwen3:30b
```

然后在 Web UI 中核对 AI 设置。

---

### Oracle 报 ORA-01017。

核对：

* 用户名
* 密码
* 服务名
* 认证模式

SYSDBA 用户请在 Web UI 中勾选 SYSDBA 选项，或使用：

```text
sys as sysdba
```

---

### 推荐的修复可以自动执行吗？

任何建议都不应盲目应用到生产环境。

RaccoonX 提供巡检结果与建议处置动作。数据库工程师应在执行前结合实际环境审阅变更方案。

---

# 🔄 从 DBCheck 到 RaccoonX

RaccoonX 前身是 **DBCheck**。

项目从一款数据库巡检工具起步，逐步扩展为更完整的数据库运维平台。

**RaccoonX** 这个名字代表项目的下一个阶段。

```text
DBCheck
   │
   ├── 数据库巡检
   ├── 风险分析
   ├── 性能分析
   ├── AI 诊断
   ├── 监控
   ├── 插件
   └── 自动化
          ↓
      RaccoonX
```

原 DBCheck 名称仍可能出现在：

* 仓库地址
* Docker 镜像名
* 既有部署配置
* 历史文档
* 既有脚本

随着 RaccoonX 品牌演进，这些将逐步统一。

> **RaccoonX — 原名 DBCheck。**

---

# 🤝 参与贡献

RaccoonX 是开源项目，欢迎各种形式的贡献。

你可以通过以下方式参与：

* ⭐ 给仓库点 Star
* 🐛 报告 Bug
* 💡 提交功能建议
* 🗄️ 完善数据库巡检规则
* 🔌 开发插件
* 📝 完善文档
* 🌍 完善翻译
* 🔧 提交 Pull Request
* 📢 把 RaccoonX 分享给其他数据库工程师

提交 Pull Request 前，请先阅读：

```text
CONTRIBUTING.md
```

---

# 🐛 问题与功能建议

请通过 GitHub Issues 提交：

* Bug 报告
* 功能建议
* 数据库兼容性问题
* 安装问题
* 性能问题
* 文档问题

报告数据库专属问题时，请提供：

```text
数据库类型
数据库版本
RaccoonX 版本
操作系统
安装方式
相关报错信息
复现步骤
```

发帖前请先移除密码、凭据、IP 地址等敏感信息。

---

# 💬 社区

欢迎围绕以下话题交流：

* 数据库运维
* DBA 自动化
* 数据库巡检
* 数据库性能
* AI 辅助数据库运维
* 插件开发
* 开源开发
* 数据库兼容性

不属于 Bug 报告的疑问与想法，请使用 GitHub Discussions。

---

# 🙏 致谢

RaccoonX 参考并借鉴了数据库社区的项目、工具与思路。

特别感谢以下项目：

* [Zhh9126/MySQLDBCHECK](https://github.com/Zhh9126/MySQLDBCHECK)
* [Zhh9126/SQL-SERVER-CHECK](https://github.com/Zhh9126/SQL-SERVER-CHECK)

感谢每一位为数据库社区与开源社区贡献力量的人。

---

# ❤️ 支持项目

RaccoonX 基于 **Apache License 2.0** 开源。

如果 RaccoonX 对你有帮助，有很多方式可以支持这个项目。

### ⭐ 点个 Star

一个 Star 能让更多数据库工程师发现 RaccoonX。

```text
使用它
  ↓
喜欢它
  ↓
⭐ Star 它
  ↓
分享它
  ↓
更多人发现它
  ↓
更多反馈
  ↓
更好的 RaccoonX
```

### 🐛 报告 Bug

一份好的 Bug 报告比一个 Star 更有价值。

### 💡 提出功能建议

你的一线需求决定着接下来做什么。

### 🔧 贡献代码

欢迎提交 Pull Request。

### 📢 分享项目

如果你认识可能用得上 RaccoonX 的 DBA 或数据库工程师，把项目分享出去就是最有价值的支持之一。

---

## ☕ 赞助

一些用户通过捐赠支持了这个项目。

金额从来不是最重要的。

对一个独立开源项目来说，一笔小小的捐赠意味着：

> 有人真正用过它。
> 有人注意到了它。
> 有人相信它值得继续做下去。

感谢每一位通过捐赠、Star、Issue、Pull Request、建议、文章、测试，或只是向另一位工程师提起 RaccoonX 来支持项目的人。

<img src="snapshot/pay.png" alt="RaccoonX 赞助二维码" width="800" />

<img src="snapshot/dbcheck-badge-800w.png" alt="RaccoonX 支持者徽章" width="800" />

> 赞助时请备注姓名或昵称 ❤️

### 社区支持者

| 日期       | 昵称          | 编号      |
| ---------- | ------------- | --------- |
| 2026-04-28 | 自由的风      | No.000001 |
| 2026-04-29 | 黄嵘          | No.000002 |
| 2026-05-04 | 张佰政        | No.000003 |
| 2026-06-02 | 残酷月光      | No.000004 |
| 2026-06-03 | 大树          | No.000005 |
| 2026-06-07 | 岳彩波（Adil0518） | No.000006 |
| 2026-06-17 | 轩            | No.000007 |
| 2026-06-18 | 卿云          | No.000008 |
| 2026-06-18 | yuanlnet      | No.000009 |
| 2026-06-18 | 赵法威        | No.000010 |
| 2026-06-19 | 类延良        | No.000011 |
| 2026-06-19 | 渺渺兮予怀    | No.000012 |
| 2026-09-06 | leon          | No.000013 |
| 2026-09-24 | James.Yao          | No.000014 |
| 2026-10-10 | acdante-zhang          | No.000015 |
| 2026-11-13 | yunlong          | No.000016 |
| 2026-11-17 | 东西南北          | No.000017 |
| 2026-11-18 | C*d          | No.000018 |
| 2026-12-10 | *维          | No.000019 |
---

# 📜 开源协议

RaccoonX 是基于以下协议的开源软件：

**Apache License 2.0**

完整协议文本见：

```text
LICENSE
```

依据 Apache License 2.0 的条款，你可以自由地使用、修改、分发本项目并基于其构建。

---

# ⚠️ 第三方商标声明

本项目中提及的名称、徽标、商标与数据库技术归其各自所有者所有。

它们在 RaccoonX 中的出现仅表示与对应技术的兼容或集成，不构成任何背书、从属或合作关系。

---

# 🦝 持续构建

RaccoonX 不是由一个大团队打造的。

它靠代码、反馈、Issue、想法、测试、文档、贡献，以及每一位选择使用它的人成长。

```text
一次拉取一小步，
我们持续构建。

🦝 RaccoonX
```

**感谢你成为 RaccoonX 社区的一员。**

---

## 在星光之下，继续前行

「星星的孩子」是孤独症儿童的另一个名字。他们生活在人群里，却常常用自己的方式感知世界：不善表达，难以交流，学会一个平常的动作也要花更长时间。他们不是不想走近我们，只是需要更多时间，也需要世界多一些耐心。

每个孩子身后，都有一个默默支撑的家庭。一节几十分钟的康复课，往往意味着几个小时的往返；一个微小的进步，背后是数不清的重复与坚持。他们最需要的，除了康复资源，还有理解、接纳，和一份能喘口气的支持。我们常常关注孩子能走多远，却容易忽略：那个一直牵着孩子的人，也已经走了很远。

我也是这样一位家长。我的儿子是孤独症儿童。每周带他做康复训练，我常坐在教室外的走廊上等待——那些时间里，我继续做着 RaccoonX。

从 DBCheck 到 RaccoonX，这个项目几乎没有完整的开发周期：电脑放在康复机构的走廊里，手机开着热点，趁上课间隙处理一个 Issue、修一条巡检 SQL；下课了合上电脑，牵着他回家；等他睡了，再打开电脑打包、发布。

22 种数据库、839 条巡检规则，就是一个普通父亲在生活缝隙里没有放下的坚持。

有人问我为什么坚持做开源。没有宏大的理由：能做一点事，就尽量做好，让同行少熬一次夜，让问题提前被发现，让重复的工作简单一些。技术解决不了生活里的所有难题，但至少能让一些事情容易一点。

生活也教会我：每个人都有自己的难处，我们看到的只是别人生活的一小部分，不必轻易评判，多一些理解。

所以想借 RaccoonX 这个机会发出一个小小的呼吁：**请多关注孤独症儿童，也请多关注他们背后的家庭。** 一次耐心的等待、一句善意的提醒、一个包容的眼神，都可能让一个家庭少一些尴尬，多一份温暖。也希望社会给这些家庭更多实际支持：康复资源更容易获得，照护者有机会喘息，每个孩子都能按自己的节奏成长。

RaccoonX 将继续以 Apache License 2.0 开源，社区版保持免费开源。感谢每一位点亮 Star、提交 Issue、贡献代码或使用它的人，是你们让独自坚持的事情有了回声。

有些问题不会因为着急就解决，有些路也没有捷径。孩子在慢慢长大，代码也继续写下去。

**愿每一颗星星，都被这个世界看见。**
**愿每一个守护星星的家庭，都有人理解，有人同行。**

— Jack Ge，RaccoonX 创作者与维护者

---

**作者：** [Jack Ge](https://github.com/fiyo)
**项目：** RaccoonX — 原名 DBCheck
**官网：** https://raccoonx.cn/
**邮箱：** [sdfiyon@gmail.com](mailto:sdfiyon@gmail.com)
