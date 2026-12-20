# 🦝 RaccoonX

![RaccoonX Logo](assets/web/dbcheck_logo_info.png)

### Open Source Intelligent Database Inspection & Operations Platform

> **RaccoonX** is an open-source, cross-platform database inspection and operations platform designed for DBAs, database engineers, DevOps teams, and infrastructure teams.
>
> Formerly known as **DBCheck**.

[![Version](https://img.shields.io/badge/Version-v26.12.20.0-blue.svg)](https://github.com/fiyo/DBCheck/releases/latest)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)]()
[![AI](https://img.shields.io/badge/AI-Ollama%20%7C%20OpenAI-orange.svg)]()
[![RAG](https://img.shields.io/badge/RAG-Knowledge%20Base-red.svg)]()
[![WebUI](https://img.shields.io/badge/WebUI-Flask-success.svg)]()
[![Docker Pulls](https://img.shields.io/docker/pulls/jackge12345/dbcheck?style=flat-square\&label=Docker%20Pulls\&cacheSeconds=300)](https://hub.docker.com/r/jackge12345/dbcheck)
[![GitHub Stars](https://img.shields.io/github/stars/fiyo/DBCheck?style=flat-square\&label=Stars)](https://github.com/fiyo/DBCheck/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/fiyo/DBCheck?style=flat-square\&label=Forks)](https://github.com/fiyo/DBCheck/network/members)

> 🗄️ **22 database types**
> 🔍 **839 inspection rules**
> 🤖 **AI-assisted diagnostics**
> 🔌 **Extensible plugin architecture**
> 📜 **Apache License 2.0**

If RaccoonX is useful to you, consider giving the repository a ⭐.

A Star helps more database engineers discover the project and is one of the simplest ways to support an independent open-source project.

---

## 🌐 Project Links

* **Website:** https://raccoonx.cn/
* **GitHub:** https://github.com/fiyo/DBCheck
* **Docker Hub:** https://hub.docker.com/r/jackge12345/dbcheck
* **English:** `README.md`
* **中文:** [README_zh.md](./README_zh.md)
* **Issues:** https://github.com/fiyo/DBCheck/issues
* **Discussions:** https://github.com/fiyo/DBCheck/discussions
* **Changelog / Releases:** [CHANGELOG.md](./CHANGELOG.md) · [All releases](https://github.com/fiyo/DBCheck/releases)

---

# 🖼️ Screenshots

**Home — real-time monitoring overview**

<img src="snapshot/home-monitor.png" alt="RaccoonX Home and Real-time Monitoring" width="1000" />

**Monitoring Screen — digital twin 3D campus**

<img src="snapshot/digital-twin.jpg" alt="RaccoonX Monitoring Screen Digital Twin" width="1000" />

---

# 🦝 Why RaccoonX?

Database environments are becoming increasingly complex.

A typical production environment may contain:

* MySQL
* PostgreSQL
* Oracle
* SQL Server
* DM8
* TiDB
* OceanBase
* Redis
* MongoDB
* ClickHouse
* and many other database systems.

Traditional database inspection often depends on manually executing SQL scripts, checking operating-system resources, collecting screenshots, analyzing slow SQL, and writing inspection reports.

RaccoonX tries to bring these tasks together into one open-source platform.

### RaccoonX helps you:

```text
Connect
   ↓
Inspect
   ↓
Collect
   ↓
Analyze
   ↓
Identify Risks
   ↓
Generate Reports
   ↓
Track Changes
   ↓
AI-assisted Diagnosis
```

It can be used as a standalone database inspection tool or as part of a broader database operations workflow.

---

# 📊 Project Milestones

RaccoonX started as **DBCheck** and has evolved through continuous development and community feedback.

| Milestone          |         Status |
| ------------------ | -------------: |
| GitHub Stars       |       **180+** |
| GitHub Forks       |        **60+** |
| Database types     |        **22** |
| Inspection rules   |       **839** |
| Languages          |          **9** |
| License            | **Apache 2.0** |

Docker pull counts change frequently and are shown live by the badge at the top of this page instead of being hard-coded here. They represent image pulls and should not be interpreted as the number of unique users or installations.

### ⭐ Help us reach the next milestone

If you have used RaccoonX, tested it, learned from it, or simply find the project interesting:

**Give it a Star.**

```text
Every Single Pull
        ↓
   Keep Building
        ↓
   ⭐ Star RaccoonX
```

---

# ✨ Features at a Glance

| Feature                      | Description                                                                                  |
| ---------------------------- | -------------------------------------------------------------------------------------------- |
| 🗄️ Data Source Manager      | Unified management of database instances, grouping, batch inspection, CSV import/export      |
| 📋 Database Inspection       | 22 database types and 839 inspection rules with automated Word reports                     |
| 🔌 Plugin System             | Independent plugin lifecycle, plugin data, templates, baselines and rules                    |
| 🔍 Slow Query Analysis       | Execution plans, I/O patterns, lock waits and AI-assisted analysis                           |
| 🔒 Lock Diagnostics          | Blocking chains, deadlocks, long transactions and remediation suggestions                    |
| 📊 Index Health              | Missing, redundant and long-unused index analysis                                            |
| ⚙️ Configuration Baseline    | Compare database parameters against configurable recommended values                          |
| 📈 Historical Analysis       | Multi-round inspection history, trends and before/after comparisons                          |
| 🤖 AI Diagnostics            | Local Ollama or compatible cloud APIs for AI-assisted analysis                               |
| 💬 AI Inspection Chat        | Natural-language interaction with the inspection system                                      |
| 🧰 MCP Server                | Exposes 12 tools (9 read-only + 3 approval-gated writes) to Claude, Cursor and other MCP clients |
| 📡 Real-time Monitoring      | Connections, latency, throughput and availability monitoring                                 |
| 🖥️ Server Inspection        | CPU, memory, disk, network, services and processes                                           |
| 🔗 Shareable Reports         | Generate report links that can be viewed without login                                       |
| ⏰ Scheduled Tasks            | Cron-based inspection with Email/Webhook notifications                                       |
| 📚 RAG Knowledge Base        | Upload operational documentation for AI-assisted diagnosis                                   |
| 📊 Oracle AWR Analysis       | Parse Oracle AWR HTML reports and generate structured reports                                |
| 💿 DM8 Offline Storage Check | Analyze DM8 data files without a running database                                            |
| 📝 SQL Editor                | Interactive SQL editor with syntax highlighting and execution history                        |
| 🖥️ Remote Terminal          | SSH terminal with multi-tab and fullscreen support                                           |
| 📊 Monitoring Dashboard      | Three canvas modes — instance matrix, topology and Digital Twin; connection/slow-query/capacity drill-down adapts per DB type |
| 🏙️ Digital Twin 3D Campus    | 33 DB-type parks rendered with offline Three.js, theme-aware palette, collision-free labels and hover metrics |
| 🧠 Intelligence Center       | Multi-expert collaborative diagnosis with iterative replanning and reviewer verification      |
| 🧩 Workflow Orchestration    | Visually orchestrate inspection actions (DAG) with one-click built-in marketplace templates   |
| 🛡️ Xinchuang Compliance      | Compliance scoring by DB type with replacement checklist and mapping                          |
| 🌐 Digital Twin Snapshots    | Topology snapshots, configuration drift detection, capacity and health replay                 |
| 📏 Smart Baseline            | Cross-instance configuration drift detection and capacity forecasting (Fleet view)            |
| ✍️ SQL Audit & Write Tickets | Write-SQL audit state machine with approval gate (WriteGate): auto-read, approved-write, full audit |
| 💾 Disaster Recovery Backup  | Scheduled database/file backups with retention and health tracking                           |
| 🌍 Multi-language UI         | Chinese, English, Traditional Chinese, Japanese, Korean, Spanish, French, German and Russian |

---

# 🗄️ Supported Databases

RaccoonX currently supports **22 database and data systems**.

| Database      | Driver                  | Default Port | Notes                      |
| ------------- | ----------------------- | -----------: | -------------------------- |
| MySQL         | pymysql                 |         3306 | 5.6 / 5.7 / 8.0+           |
| MariaDB       | pymysql                 |         3306 | 10.3+                      |
| PostgreSQL    | psycopg2                |         5432 | 10+                        |
| Oracle        | oracledb / JPype1 + ojdbc |       1521 | 11g R2 / 12c / 19c / 21c+, native or JDBC |
| SQL Server    | pyodbc / JDBC           |         1433 | 2012+, native or JDBC     |
| DM8           | dmpython                |         5236 | Dameng                     |
| TiDB          | pymysql                 |         4000 | MySQL protocol             |
| IvorySQL      | psycopg2                |         5333 | PostgreSQL compatible      |
| YashanDB      | yashandb                |         1688 | Oracle compatible          |
| KingbaseES    | psycopg2                |        54321 | PostgreSQL compatible      |
| GBase 8s      | JDBC                    |         9088 | JDK + JDBC                 |
| UXDB          | JDBC                    |        33060 | PostgreSQL compatible      |
| HGDB (HighGo) | JDBC                    |         5866 | PostgreSQL compatible      |
| Vastbase G100 | JDBC                    |         5432 | Vastbase, openGauss kernel |
| HaloDB        | JDBC                    |         5432 | Xihe Data, PG/Oracle dual-compatible |
| GBase 8a      | JDBC                    |         5258 | Column-store warehouse     |
| MongoDB       | pymongo                 |        27017 | 4.0+                       |
| DB2 LUW       | JDBC                    |        50000 | 11.5+ / 12.x               |
| OceanBase     | pymysql                 |         2881 | MySQL tenant               |
| TDSQL-C MySQL | pymysql                 |         3306 | MySQL compatible           |
| Redis         | redis-py                |         6379 | 3.0+, standalone and cluster |
| ClickHouse    | JDBC                    |         8123 | 21.8+                      |

> **Oracle JDBC**
>
> Oracle JDBC is implemented as an independent plugin using JPype and the Oracle JDBC driver. It is useful in environments where Oracle Instant Client cannot be installed.

---

# 🚀 Quick Start

## 🐳 Docker — Recommended

Docker is the easiest way to start RaccoonX. **Docker Compose is recommended**: among Docker deployment options, it is the only one that supports one-click "Auto Upgrade" in the web UI, and it configures volumes, networking, DM8 library paths and the upgrade sidecar in one step.

> Deploying from a **binary/archive package** also supports one-click upgrade in the web UI (the native upgrade path for non-Docker environments, no sidecar required); this section only covers Docker specifics.

### Recommended: Docker Compose (supports online auto-upgrade)

**With the source repo**: run in the repository's `deploy/` directory:

```bash
cd deploy
docker compose pull && docker compose up -d
```

> You can also run from the repository root: `docker compose -f deploy/docker-compose.yml pull && docker compose -f deploy/docker-compose.yml up -d`.

**Without source code (image / binary package only)**: save the `docker-compose.yml` below into any empty directory, then run `docker compose pull && docker compose up -d` in that directory. This is an "image-only" version with the `build:` sections removed — it just pulls images from Docker Hub, needs no source, `Dockerfile` or `sidecar/` directory, and works identically (including the web UI "Auto Upgrade").

<details>
<summary>📄 Expand full docker-compose.yml (copy from here)</summary>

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

> To pin a version: replace `latest` in `image:` with a `v`-prefixed tag (e.g. `v26.12.20.0`) in **both** services. Pinning means the sidecar keeps using that version and stops following `latest` — keep `latest` if you want web UI "Auto Upgrade" to keep working.

> **No need to run `docker pull` first**: `docker compose pull` automatically fetches both the main image and the `dbcheck-upgrader` sidecar. The standalone `docker pull jackge12345/dbcheck:latest` (or `docker pull ghcr.io/fiyo/dbcheck:latest`) shown in the release notes is redundant — the ghcr pull in particular has no effect, since compose uses the Docker Hub image `jackge12345/dbcheck:latest`. Just run the compose command above.

This single command replaces all the parameters you used to pass manually — **no need** for `-p 5003:5003`, `-v`, or `-e LD_LIBRARY_PATH=...`:

| Written manually before | Configured in compose? |
| --- | --- |
| `-p 5003:5003` | ✅ `ports: ["5003:5003"]` |
| `-v dbcheck_data:/app/data` | ✅ all three named volumes `dbcheck_data` / `dbcheck_pro_data` / `dbcheck_reports` persisted |
| `-e LD_LIBRARY_PATH=...` | ✅ set automatically by the image entrypoint (both dmPython and dmssl dirs; DM8 works out of the box) |
| stop/swap image by hand | ✅ a `dbcheck-upgrader` sidecar is started; click "Auto Upgrade" in the UI to back up, pull the new image and rebuild with the original config — data is preserved |

> Image tags carry a `v` prefix (e.g. `v26.12.20.0`). The `latest` tag below is updated automatically by release CI when a tag is pushed — no manual edit needed.

Open:

```text
http://localhost:5003
```

Default credentials:

```text
Username: admin
Password: admin123
```

Please change the password after the first login.

---

## 🐳 Using the image only (no compose)

If you must use a standalone `docker run` (**no online auto-upgrade** in this mode — only the manual steps in the UI), mount all three data volumes and use a `v`-prefixed image tag:

```bash
docker pull jackge12345/dbcheck:v26.12.20.0
docker run -d -p 5003:5003 --name dbcheck \
  -v dbcheck_data:/app/data \
  -v dbcheck_pro_data:/app/data/pro_data \
  -v dbcheck_reports:/app/data/reports \
  jackge12345/dbcheck:v26.12.20.0
```

> Tags without the `v` prefix (e.g. `26.12.20.0`) do not exist and will fail to pull. The GHCR image `ghcr.io/fiyo/dbcheck:v26.12.20.0` works too. DM8's `LD_LIBRARY_PATH` is baked into the image — no need to pass `-e`.

> **GBase 8s**
>
> The Docker image includes the required JDK and JDBC driver. GBase 8s can be used without additional driver installation when running through the provided image.

### 🐧 Kylin / ARM64 domestic server deployment

The official image is a **multi-architecture image** (`linux/amd64` + `linux/arm64`). `docker pull`
picks the right one automatically, so Kylin servers reporting `aarch64` from `uname -m`
(Kunpeng 920 / Phytium S2500, S5000C) work out of the box.

The image ships its own user-space runtime (Debian 12 / glibc 2.36), isolated from the host's glibc,
so the host only needs **kernel ≥ 4.x** — Galaxy Kylin V10 SP3 ships kernel 4.19.90 and fully qualifies.

```bash
uname -m                                      # expect aarch64
cd deploy && docker compose pull && docker compose up -d   # recommended: multi-arch auto-selects arm64, supports auto-upgrade
```

To pin a version (tag **with a `v` prefix**; see the Releases page), edit `deploy/docker-compose.yml` and replace `latest` in `image:` with `v26.12.20.0`, then `docker compose up -d`. Or pull the image directly:

```bash
docker pull jackge12345/dbcheck:v26.12.20.0
```

> **Pin a `v`-prefixed version tag**
>
> The image is now natively multi-arch (`linux/amd64` + `linux/arm64`), so `latest` works out of the box. If the pull fails with
> `no matching manifest for linux/arm64`, retry with a pinned version.

**Driver differences on arm64**

| Database | arm64 | Notes |
| -------- | :---: | ----- |
| MySQL / MariaDB / TiDB / OceanBase / TDSQL-C | ✅ | Pure-Python drivers, architecture independent |
| PostgreSQL family (IvorySQL, Kingbase, UXDB, HGDB, Vastbase, HaloDB) | ✅ | psycopg2 is architecture independent |
| DM8 (Dameng) | ✅ | Uses the pure-Java JDBC driver in the image, no native client needed |
| YashanDB | ✅ | Driver is a pure-Python wheel (`py3-none-any`) |
| MongoDB / Redis / ClickHouse | ✅ | Architecture independent |
| SQL Server | ⚠️ | Install msodbcsql18 yourself (the image ships only the unixodbc driver manager) |
| Oracle | ⚠️ | Thick mode needs the x86_64 Instant Client and is unavailable on arm64; thin mode and the oracle_jdbc path work |
| GBase 8s | ⚠️ | The native Python driver needs the GBase SDK — use the JDBC path on arm64 |

> **Pick the right install method for Kylin / ARM64 servers**
>
> Linux binaries are published for **x86_64 and aarch64**, both built in
> `manylinux_2_28` containers and requiring glibc >= 2.28. Pick by `uname -m`:
>
> - `x86_64` -> `RaccoonX-Linux-x86_64-*.tar.gz` (Galaxy Kylin V10 SP3 x86_64)
> - `aarch64` -> `RaccoonX-Linux-aarch64-*.tar.gz` (Kunpeng 920 / Phytium, Kylin V10 arm64)
>
> Unpack and run `bash start.sh`. Older glibc 2.17 systems (CentOS 7) still need the
> multi-arch image above; Oracle thick / GBase native drivers remain x86_64-only.
> Do not build on a newer glibc host and copy the binary over: `GLIBC_2.34 not found`.

---

# 💻 Source Installation

## Requirements

* Python 3.10+
* Git
* Database-specific Python drivers
* Additional JDBC / ODBC dependencies where required

Clone the repository:

```bash
git clone https://github.com/fiyo/DBCheck.git
cd DBCheck
```

Install dependencies:

```bash
pip install -r deploy/requirements.txt
```

Start the Web UI:

```bash
python web_ui.py
```

Open:

```text
http://localhost:5003
```

---

## CLI Mode

Chinese interface:

```bash
python -m entrypoints.cli
```

English interface:

```bash
python -m entrypoints.cli --lang en
```

Web interface:

```bash
python web_ui.py
```

---

# 🔍 Database Inspection

RaccoonX provides configuration-driven database inspection.

The inspection engine collects database metadata, configuration, performance information, resource usage and security-related information, then evaluates them against inspection rules.

Typical workflow:

```text
Database
   │
   ├── Connection
   │
   ├── Metadata
   │
   ├── Configuration
   │
   ├── Performance
   │
   ├── Sessions
   │
   ├── Locks
   │
   ├── Storage
   │
   ├── Security
   │
   └── SQL
          ↓
    Inspection Engine
          ↓
     Risk Analysis
          ↓
    Recommendations
          ↓
      Word Report
```

---

# 📋 Inspection Coverage

RaccoonX includes database-specific inspection templates.

Typical inspection dimensions include:

| Dimension         | Coverage                                        |
| ----------------- | ----------------------------------------------- |
| Basic Information | Version, instance, database information         |
| Sessions          | Active sessions and connection usage            |
| Memory            | Memory configuration and utilization            |
| Storage           | Tablespaces, files and capacity                 |
| Configuration     | Important database parameters                   |
| Security          | Users, privileges and security configuration    |
| SQL               | Top SQL and slow queries                        |
| Locks             | Blocking sessions and lock waits                |
| Replication       | Replication / Data Guard status where supported |
| Backup            | Backup readiness and related configuration      |
| Statistics        | Object and optimizer statistics                 |
| Performance       | Database performance indicators                 |
| Availability      | Database and service status                     |

Coverage varies by database type.

---

# 📊 Word Inspection Reports

RaccoonX can automatically generate structured Word inspection reports.

A typical Oracle report contains:

| Chapter      | Content                                                                  |
| ------------ | ------------------------------------------------------------------------ |
| Cover        | Database name, version, host, inspector and timestamp                    |
| Chapter 1    | OS host information                                                      |
| Chapter 2    | Database basic information                                               |
| Chapter 3    | Tablespaces                                                              |
| Chapter 4    | SGA / PGA                                                                |
| Chapter 5    | Key parameters                                                           |
| Chapter 6–19 | Undo, Redo, Archive, DG, RAC, ASM, Sessions, Performance, Security, etc. |
| Chapter 20   | Risks & Recommendations                                                  |
| Chapter 21   | AI Diagnostic Suggestions                                                |
| Chapter 22   | Report Notes                                                             |

Report chapters can be configured through the Web UI.

---

# ⚠️ Intelligent Risk Analysis

RaccoonX evaluates collected information against configurable inspection rules.

A risk item can contain:

* Risk description
* Current value
* Recommended value
* Risk level
* Related SQL
* Recommended action
* Executable SQL where applicable

Example workflow:

```text
Detected Risk
     ↓
Understand the Risk
     ↓
View Recommendation
     ↓
Review SQL
     ↓
Confirm
     ↓
Execute Fix
```

Dangerous operations such as:

```text
DELETE
DROP
TRUNCATE
```

require secondary confirmation.

All execution operations are logged.

> Risk recommendations are reference information. Always evaluate changes against your actual production architecture, workload and business requirements before execution.

---

# 🐢 Deep Slow Query Analysis

RaccoonX can analyze slow or expensive SQL using multiple dimensions.

Analysis may include:

* SQL text
* Execution plan
* Execution time
* CPU usage
* I/O behavior
* Lock waits
* Index usage
* Execution frequency
* Resource consumption
* Historical information
* AI-assisted diagnosis

The goal is to connect SQL symptoms with database and system evidence rather than looking at SQL text alone.

---

# 🔒 Lock & Blocking Diagnostics

Lock analysis provides information such as:

* Blocking sessions
* Blocked sessions
* Blocking chains
* Lock waits
* Long transactions
* Deadlock statistics
* Session relationships
* Suggested remediation actions

For supported databases, remediation SQL can be generated directly from the risk analysis interface.

---

# 📊 Index Health Analysis

RaccoonX analyzes index-related conditions including:

* Potentially missing indexes
* Redundant indexes
* Long-unused indexes
* Index statistics
* Index-related SQL performance issues

Recommendations should always be reviewed against actual workload characteristics before applying changes.

---

# ⚙️ Configuration Baseline

RaccoonX provides configurable baseline management.

The Web UI can be used to define:

* Recommended values
* Thresholds
* Compliance rules
* Database-specific configuration
* Inspection rules

Examples include:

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

The baseline engine compares actual database parameters with configured recommendations.

---

# 📈 Historical Trend Analysis

Inspection results can be retained locally and analyzed over multiple inspection rounds.

Historical analysis can show:

* Resource trends
* Configuration changes
* Risk changes
* Performance changes
* Before / after comparisons
* Risk evolution over time

This makes it possible to move from:

```text
One-time Inspection
```

to:

```text
Continuous Database Health Tracking
```

---

# 📡 Real-time Monitoring

The Web UI provides real-time monitoring for supported database types.

Typical metrics include:

* Response latency
* QPS / TPS
* Active connections
* Total connections
* Running sessions
* Availability
* Slow queries
* Active connection heatmaps

The monitoring dashboard automatically adapts to the capabilities of each database type.

For database types without deep metrics support, RaccoonX can provide TCP-level connectivity information including:

* Reachable / unreachable timeline
* Availability percentage
* Authentication failure
* Port unreachable
* Circuit-breaker state
* Unsupported deep-collection status

---

# 🖥️ Monitoring Dashboard and Digital Twin

The full-screen dashboard is available at **`/monitor-screen`**. It offers three switchable canvas modes:

| Mode | What it shows |
| ---- | ------------- |
| Instance matrix | Compact status grid whose column count and per-screen capacity adapt to the available width, with drill-down into connections, slow queries and capacity |
| Topology | Database-logo cards on a single-bus backbone, status-coloured branches and flow particles |
| Digital Twin | A 3D campus rendered by a bundled, offline **Three.js r128** build (MIT) — no external network access required |

The selected canvas is remembered in the browser, so the dashboard reopens in the same mode next time. The default camera starts at 0.8× the full-scene radius for a closer first view; the mouse wheel can still zoom out to the whole campus.

### Digital Twin 3D campus

* **33 independent parks** — one per supported database type plus Redis and Redis Cluster; `halodb` and `highgo` each have their own park, and building shapes differ by database type.
* **Campus layout** — orthogonal road network, ground-level nameplates, perimeter greenery and a central RaccoonX data core. Parks without instances keep a default ground plane and reserved base; active instances are grouped closer to the core.
* **Readable labels** — screen-space DOM nameplates use real DOM rectangles for collision avoidance and density control, so labels no longer cover buildings. Hovering shows type, name, IP, port, status, QPS, active connections, tablespace usage and a QPS trend line.
* **Theme aware** — campus, roads, text and nameplates follow the ten dashboard themes; light themes automatically switch to dark text.
* **Responsive** — when both auxiliary panels on one side are collapsed, that rail shrinks to a 46 px icon strip and the matrix expands; the 3D canvas is repainted after the transition so it never stays at the intermediate width.

The Digital Twin canvas honours the same data-source grouping and access control as the rest of the dashboard.

---

# 🔥 Slow Query & Connection Heatmap

The monitoring interface provides heatmap visualization for:

* Slow queries
* Active connections
* Time distribution
* Connection activity

Auto-refresh can be configured between:

```text
5s – 60s
```

CSV export is also supported.

---

# 🤖 AI Smart Diagnostics

RaccoonX supports AI-assisted database diagnostics.

The AI layer can analyze inspection results and provide:

* Risk explanations
* Possible root causes
* Optimization suggestions
* SQL analysis
* Configuration suggestions
* Operational recommendations

## Local AI with Ollama

For environments where database information should remain local:

```bash
ollama pull qwen3:30b
ollama pull nomic-embed-text
```

Then start RaccoonX:

```bash
python web_ui.py
```

Configure the AI backend from the AI Settings page.

### Supported AI Backends

| Backend    | Description                  |
| ---------- | ---------------------------- |
| `ollama`   | Local AI deployment          |
| `openai`   | OpenAI-compatible cloud APIs |
| `disabled` | Disable AI                   |

When using Ollama, inspection data can remain within the local environment.

> AI-generated recommendations should be reviewed by qualified database engineers before being applied to production systems.

---

# 💬 AI Chat Inspection

RaccoonX includes an AI interaction panel in the Web UI.

Instead of navigating through every inspection option manually, users can interact with the inspection workflow using natural language.

For example:

```text
Show me the databases with the highest connection usage.

Analyze the slow SQL of this instance.

What are the highest-risk configuration items?

Explain why this database has high I/O.

Compare the current inspection with the previous inspection.
```

Available capabilities depend on the configured database and AI backend.

---

# 📚 RAG Knowledge Base

RaccoonX includes a local knowledge-base capability.

Supported document types include:

* PDF
* Word
* Markdown
* TXT

Documents can be vectorized and retrieved during AI diagnosis.

Typical workflow:

```text
Upload Documentation
        ↓
Vectorization
        ↓
Knowledge Retrieval
        ↓
Database Inspection
        ↓
AI Diagnosis
        ↓
Context-aware Suggestions
```

This allows organizations to combine database inspection data with their own operational documentation and standards.

---

# 🔌 Plugin Architecture

RaccoonX uses an extensible plugin architecture.

Plugins can manage their own:

* Lifecycle
* Metadata
* Inspection templates
* Baselines
* Rules
* Plugin-specific data

Typical plugin structure:

```text
plugins/available/your_plugin/
├── plugin.json
├── main_plugin.py
├── template_data.json
├── baseline_data.json
└── rules/
```

A plugin can be installed, enabled, disabled and uninstalled through the Web UI.

---

## Built-in Plugins

| Plugin        | Database                      | Description                                          |
| ------------- | ----------------------------- | ---------------------------------------------------- |
| MongoDB       | MongoDB 4.0+                  | Connection status, database statistics, slow queries |
| Oracle JDBC   | Oracle 11g / 12c / 19c / 21c+ | JDBC-based Oracle inspection                         |
| DB2 JDBC      | DB2 LUW 11.5+ / 12.x          | JDBC inspection and system catalog analysis          |
| Redis         | Redis 3.0+                    | Memory, clients, persistence, replication, security  |
| Redis Cluster | Redis Cluster                 | Topology, slots, nodes and failover                  |
| UXDB JDBC     | UXDB 2.x                      | PostgreSQL-compatible inspection                     |
| HGDB JDBC     | HGDB V9                       | PostgreSQL-compatible inspection                     |
| TDSQL-C MySQL | TDSQL-C                       | MySQL-compatible inspection                          |

Plugin development documentation:

```text
docs/plugin/
```

---

# 🖥️ Server Inspection

Server inspection is independent of database inspection.

It can collect:

* CPU
* Memory
* Disk
* Network
* Processes
* Services
* System resources

A separate server inspection report can be generated.

This allows database and operating-system information to be considered together during troubleshooting.

---

# 🖥️ Remote Terminal

RaccoonX includes an SSH-based remote terminal.

Supported features include:

* Password authentication
* SSH key authentication
* Multiple terminal tabs
* Fullscreen mode

This can be useful when database diagnosis requires checking the underlying host.

---

# 🔗 Shareable Reports

Inspection reports can be shared through generated links.

Supported capabilities include:

* One-click sharing
* Viewing without login
* Permission isolation
* Visit counting
* Immediate deletion

Example:

```text
/share/<share_id>
```

---

# ⏰ Scheduled Inspections

RaccoonX supports scheduled inspection tasks based on Cron expressions.

Common schedules include:

```text
Daily
Weekdays
Weekly
Monthly
Custom Cron
```

After an inspection is completed, notifications can be sent through:

* Email
* Webhook
* WeCom
* DingTalk
* Custom JSON Webhook

Word inspection reports can be attached to email notifications.

---

# 💾 Disaster Recovery Backup

RaccoonX includes a disaster recovery backup module.

Supported targets include:

* MySQL
* MariaDB
* PostgreSQL
* Files

Features include:

* Scheduled backups
* Cron scheduling
* Retention cleanup
* Backup history
* Backup health scoring
* One-click restore points
* Webhook notifications
* Email notifications

Database passwords are encrypted at rest using Fernet and masked in API responses.

---

# 📊 Oracle AWR Analysis

Oracle AWR HTML reports can be uploaded to RaccoonX.

The system can parse key performance information and generate a structured Word analysis report.

AI-assisted analysis can also be enabled.

Typical workflow:

```text
Oracle AWR HTML
       ↓
Upload
       ↓
Parse
       ↓
Analyze
       ↓
Generate Report
       ↓
AI-assisted Diagnosis
```

---

# 💿 DM8 Offline Storage Check

RaccoonX supports DM8 storage inspection without a running database instance.

It can directly inspect:

```text
.DBF
dm.ctl
```

Supported modes:

* Local directory
* Remote SSH server

The storage scanner can identify suspicious blocks based on binary patterns.

Examples include:

```text
ZERO_PAGE
CONSTANT_FILL
TRUNCATED
```

Detected blocks are reported by:

* Physical page number
* File offset
* Tablespace

A structured Word report can also be generated.

---

# 📝 SQL Editor

RaccoonX includes an interactive SQL editor in the Web UI.

Features include:

* SQL syntax highlighting
* Database object browsing
* Result tables
* Execution history
* Friendly error messages

The editor supports the database types available through the configured RaccoonX drivers and plugins.

---

# 🌍 Multi-language Support

RaccoonX currently supports:

1. 中文
2. English
3. 繁體中文
4. 日本語
5. 한국어
6. Español
7. Français
8. Deutsch
9. Русский

Language can be changed from:

* Web UI language selector
* CLI argument

Example:

```bash
python -m entrypoints.cli --lang en
```

The localized areas include:

* UI text
* Menus
* Reports
* AI diagnostic labels

RaccoonX also supports:

* Dark theme
* Light theme

---

# 🔌 REST API

RaccoonX provides REST APIs for automation and integration.

API Key authentication can be used to integrate RaccoonX with:

* CI/CD
* Monitoring platforms
* Automation systems
* Internal operation platforms

## Health Check

```bash
curl http://localhost:5003/api/v1/health
```

## Trigger Inspection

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

## Async Inspection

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

## API Endpoints

| Endpoint                    | Method | Description        |
| --------------------------- | ------ | ------------------ |
| `/api/v1/health`            | GET    | Health check       |
| `/api/v1/inspect`           | POST   | Trigger inspection |
| `/api/v1/inspect/{task_id}` | GET    | Query task result  |
| `/api/v1/inspects`          | GET    | Recent task list   |
| `/share/<share_id>`         | GET    | View shared report |

For production environments, use a reverse proxy such as nginx and rotate API keys regularly.

---

# 🧰 MCP Server

RaccoonX ships a **Model Context Protocol (MCP)** server that hands inspection capabilities directly to MCP-capable clients such as Claude, Cursor and Codex.

The point is simple: your AI no longer needs you to paste SQL output, screenshots or report contents. It can list your data sources, run an inspection, inspect blocking chains, check index health — and then reason about the result.

## Start it

```bash
python -m modules.mcp_server
```

It uses **stdio transport** by default (local trusted mode). The MCP client spawns the process, so no port needs to be exposed.

## Client configuration

Add this to the `mcpServers` block of Claude Desktop, Cursor or any MCP client:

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

## Available tools (12: 9 read-only + 3 write)

| Tool                          | Description                                             |
| ----------------------------- | ------------------------------------------------------- |
| `dbcheck.list_instances`      | List data sources visible to the current user (passwords always stripped) |
| `dbcheck.run_inspection`      | Run one inspection round against a data source and return the verdict |
| `dbcheck.slow_queries`        | Top slow queries, execution plans and AI optimization advice |
| `dbcheck.lock_tree`           | Blocking chains, deadlocks and long-transaction trees    |
| `dbcheck.index_health`        | Missing, redundant and long-unused indexes               |
| `dbcheck.baseline_check`      | Compare parameters against the configuration baseline    |
| `dbcheck.ai_diagnose`         | Comprehensive AI diagnosis for one instance              |
| `dbcheck.nl2sql`              | Natural language to SQL (bridged to Chat2DB as an upstream MCP server) |
| `dbcheck.bicqa_ask`           | Knowledge-base Q&A backed by BIC-QA                      |
| `dbcheck.kill_session`        | **Write.** Terminate a blocking session — returns a pending-approval ticket, never executes directly |
| `dbcheck.apply_index`         | **Write.** Create/rebuild an index — pending-approval ticket, revertible via `DROP INDEX` |
| `dbcheck.execute_sql`         | **Write.** Run arbitrary SQL — blocked by audit rules, otherwise pending approval, then controlled execution |

> **Write operations never execute over MCP**
>
> The three write tools do not touch the database directly. Each call is converted into a SQL
> statement and submitted to the same SQL audit state machine the Web UI uses (WriteGate:
> **auto-read / approved-write / full audit**). You get back `APPROVAL_REQUIRED` plus a task number;
> statements that hit a blocking rule come back as `BLOCKED_BY_RULE` and never enter the approval
> queue. **An MCP client cannot name its own approver** — approval and execution can only happen in
> the Web UI, so an AI cannot bypass approval and modify a database directly.

Tools reuse the same user-visibility checks and audit logging as the Web UI, so the permission model
is identical: over MCP an ordinary user can only see the data sources they are allowed to see.

---

# 📦 Distribution Packaging

RaccoonX can be packaged as a standalone executable using PyInstaller.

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

# 💾 Runtime Data Directory and Upgrades

All runtime data (instance configs, users and permissions, encryption key, inspection and monitoring history, reports, scheduled jobs, user-defined thresholds, etc.) lives in a single `data/` directory, separate from the application itself, so replacing the distribution on upgrade does not reset it:

| Form | Default data directory |
| --- | --- |
| Windows / macOS packaged build | `data/` next to the executable |
| Docker | `/app/data` inside the image (mount a volume) |
| Source install | `data/` at the project root |

Set `DBCHECK_DATA_DIR` to pin the data location. **Both forms are accepted** (so mounting a volume directly at `/app/data` does not produce `/app/data/data`):

```bash
# Point at the data root -> data directory = <root>/data
export DBCHECK_DATA_DIR=/srv/raccoonx

# Point at the data directory itself (named data, or already containing
# runtime data files) -> no extra /data is appended
export DBCHECK_DATA_DIR=/srv/raccoonx/data
```

On first launch of a packaged build, data left in legacy locations is migrated idempotently: `data/` next to the executable first, then `<exe>/_internal/data` inside the distribution. When both the old and new SLA/monitor history databases exist, rows are merged with primary-key deduplication, the legacy database is kept as `*.migrated_bak`, and the `.monitor_legacy_migration.json` marker prevents double counting. WAL sidecars and threshold configs are preserved as well. Regression scripts: `scripts/verify_pr97_monitor_history_migration.py` and `scripts/verify_issue66_frozen_data_dir.py`.

---

# 🧩 Environment Quick Reference

| Database                           | Python Driver       | Extra Dependencies         |
| ---------------------------------- | ------------------- | -------------------------- |
| MySQL / TiDB                       | pymysql             | —                          |
| PostgreSQL / IvorySQL / KingbaseES | psycopg2-binary     | —                          |
| Oracle                             | oracledb            | No Instant Client required |
| SQL Server                         | pyodbc              | ODBC Driver 17             |
| DM8                                | dmpython            | DM8 client libraries       |
| YashanDB                           | yashandb            | —                          |
| GBase 8s                           | jaydebeapi + JPype1 | JDK + JDBC driver          |
| Oracle JDBC                        | JPype1 + ojdbc      | JDK + ojdbc                |
| MongoDB                            | pymongo             | —                          |
| DB2 LUW                            | JPype1 + db2jcc4    | JDK + db2jcc4.jar          |
| OceanBase                          | pymysql             | —                          |
| Redis / Redis Cluster              | redis-py            | —                          |
| ClickHouse                         | JDBC                | JDK + JDBC driver          |

---

# 🌐 Reverse Proxy and Sub-path Deployment

RaccoonX can be served under a sub-path such as `https://your.domain/raccoonx/` without changing any Flask route.

**Recommended: configure it inside the app, no environment variables needed.** Open "Online Update → Offline Upgrade & Deployment Guide → Reverse Proxy Sub-path Deployment", enter the prefix (e.g. `/raccoonx`) and save. The page renders an Nginx example that matches your prefix exactly, ready to copy. It takes effect immediately without a restart, and only applies when Nginx sends a matching `X-Forwarded-Prefix` header; direct access on `http://<host>:5003` still works from the root path.

To pin the prefix or override the in-app setting, use an environment variable instead (requires a restart):

```bash
export DBCHECK_CONTEXT_PATH=/raccoonx
./dbcheck.exe
```

Environment variables take precedence over the in-app setting; `APPLICATION_ROOT` and `SCRIPT_NAME` are also accepted, and `DBCHECK_CONTEXT_PATH=/` forces the root path as an escape hatch after a misconfiguration. When no environment variable is set, `DBCHECK_TRUST_XFP=1` can be used to trust `X-Forwarded-Prefix` directly.

Example Nginx configuration — the full annotated version is [`docs/nginx/raccoonx-subpath.conf`](./docs/nginx/raccoonx-subpath.conf):

```nginx
server {
    listen 443 ssl http2;
    server_name your.domain;

    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    client_max_body_size 100m;

    location = /raccoonx { return 301 /raccoonx/; }

    # The trailing "/" strips /raccoonx before proxying, so Flask still sees /api/... and /static/...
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

    # Socket.IO needs its own location with Upgrade headers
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

The trailing slash on `proxy_pass` is what removes the prefix: without it the backend receives `/raccoonx/api/...` and returns 404. On the frontend, a small bootstrap adds the prefix to root-relative `fetch`, `EventSource`, `XMLHttpRequest`, `window.open` and Socket.IO URLs. With the in-app (header-matching) setting the session cookie path stays at the default `/`; with a fixed environment-variable prefix it is set to that prefix. Direct access at `/` stays exactly as before when no context path is configured.

---

# ❓ FAQ

### Some inspection sections appear empty. Why?

Inspection coverage varies by database type.

RaccoonX uses database-specific templates and graceful fallback mechanisms when certain metrics are unavailable.

---

### Connection failed. What should I check?

Check:

1. Database network accessibility
2. Firewall rules
3. Database listener/service status
4. Username and password
5. User privileges
6. Database-specific connection parameters

---

### GBase 8s reports "Driver not found".

When using the Docker image, the required JDK and JDBC driver are already included.

For source installation, verify the JDBC driver and JDK configuration.

---

### AI diagnostics are not working.

Check:

```bash
ollama serve
```

and verify that the selected model has been downloaded:

```bash
ollama pull qwen3:30b
```

Then verify the AI settings in the Web UI.

---

### Oracle reports ORA-01017.

Verify:

* Username
* Password
* Service name
* Authentication mode

For SYSDBA users, enable the SYSDBA option in the Web UI or use:

```text
sys as sysdba
```

---

### Are the recommended fixes safe to execute automatically?

No recommendation should be blindly applied to production.

RaccoonX provides inspection results and suggested remediation actions. Database engineers should review the proposed change against the actual environment before execution.

---

# 🔄 From DBCheck to RaccoonX

RaccoonX was previously known as **DBCheck**.

The project began as a database inspection tool and gradually expanded into a broader database operations platform.

The name **RaccoonX** represents the next stage of the project.

```text
DBCheck
   │
   ├── Database Inspection
   ├── Risk Analysis
   ├── Performance Analysis
   ├── AI Diagnostics
   ├── Monitoring
   ├── Plugins
   └── Automation
          ↓
      RaccoonX
```

The original DBCheck name may still appear in:

* Repository URLs
* Docker image names
* Existing deployment configurations
* Historical documentation
* Existing scripts

These will be gradually unified as the RaccoonX brand evolves.

> **RaccoonX — formerly known as DBCheck.**

---

# 🤝 Contributing

RaccoonX is an open-source project and contributions are welcome.

You can contribute through:

* ⭐ Star the repository
* 🐛 Report bugs
* 💡 Submit feature requests
* 🗄️ Improve database inspection rules
* 🔌 Develop plugins
* 📝 Improve documentation
* 🌍 Improve translations
* 🔧 Submit pull requests
* 📢 Share RaccoonX with other database engineers

Before submitting a pull request, please read:

```text
CONTRIBUTING.md
```

---

# 🐛 Issues & Feature Requests

Please use GitHub Issues for:

* Bug reports
* Feature requests
* Database compatibility problems
* Installation problems
* Performance issues
* Documentation problems

When reporting a database-specific issue, please provide:

```text
Database type
Database version
RaccoonX version
Operating system
Installation method
Relevant error message
Steps to reproduce
```

Please remove passwords, credentials, IP addresses and other sensitive information before posting.

---

# 💬 Community

Discussion topics are welcome, including:

* Database operations
* DBA automation
* Database inspection
* Database performance
* AI-assisted database operations
* Plugin development
* Open-source development
* Database compatibility

Use GitHub Discussions for questions and ideas that do not belong in a bug report.

---

# 🙏 Acknowledgements

RaccoonX references and builds upon ideas, tools and open-source projects from the database community.

Special thanks to the following projects:

* [Zhh9126/MySQLDBCHECK](https://github.com/Zhh9126/MySQLDBCHECK)
* [Zhh9126/SQL-SERVER-CHECK](https://github.com/Zhh9126/SQL-SERVER-CHECK)

We appreciate the work of everyone who contributes to the database and open-source communities.

---

# ❤️ Support the Project

RaccoonX is released under the **Apache License 2.0**.

If RaccoonX has been useful to you, there are many ways to support the project.

### ⭐ Give it a Star

A Star helps more database engineers discover RaccoonX.

```text
Use it
  ↓
Like it
  ↓
⭐ Star it
  ↓
Share it
  ↓
More people discover it
  ↓
More feedback
  ↓
Better RaccoonX
```

### 🐛 Report a Bug

A good bug report can be more valuable than a Star.

### 💡 Suggest a Feature

Your real-world requirements help determine what gets built next.

### 🔧 Contribute Code

Pull requests are welcome.

### 📢 Share the Project

If you know a DBA or database engineer who might find RaccoonX useful, sharing the project is one of the most valuable forms of support.

---

## ☕ Sponsorship

Some users have supported the project through donations.

The amount of a donation is not the most important thing.

For an independent open-source project, a small donation means:

> Someone used it.
> Someone noticed it.
> Someone believed it was worth continuing.

Thank you to everyone who has supported RaccoonX through donations, Stars, Issues, Pull Requests, suggestions, articles, testing, or simply telling another engineer about the project.

<img src="snapshot/pay-en.png" alt="RaccoonX Support QR Code" width="800" />

<img src="snapshot/dbcheck-badge-800w.png" alt="RaccoonX Supporter Badge" width="800" />

> Please specify your name or nickname when sponsoring ❤️

### Sponsors

| Date       | Name          | ID        |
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

# 📜 License

RaccoonX is open-source software licensed under the:

**Apache License 2.0**

See:

```text
LICENSE
```

for the complete license text.

You are free to use, modify, distribute and build upon the project according to the terms of the Apache License 2.0.

---

# ⚠️ Third-Party Trademarks

The names, logos, trademarks and database technologies mentioned in this project belong to their respective owners.

Their appearance in RaccoonX indicates compatibility or integration with the corresponding technology and does not imply endorsement, affiliation or partnership.

---

# 🦝 Keep Building

RaccoonX is not built by a large team.

It grows through code, feedback, issues, ideas, testing, documentation, contributions and the people who choose to use it.

```text
One Pull at a Time,
We Keep Building.

🦝 RaccoonX
```

**Thank you for being part of the RaccoonX community.**

---

## Under the Stars, We Keep Going

In China, children with autism are sometimes called "children of the stars." They live among us, yet often perceive the world differently: speaking is hard, connection is hard, and even a small everyday motion can take a long time to learn. They are not unwilling to reach us — they simply need more time, and a little more patience from the world.

Behind almost every one of these children stands a family holding on. A thirty-minute therapy session can mean hours of travel; a tiny step forward is built on countless repetitions. What these families need is not only access to therapy, but understanding, acceptance, and a chance to catch their breath. We often ask how far the child can go, and forget that the person holding their hand has already walked a long way.

I am one of those parents. My son is a child with autism. Every week I take him to therapy, and I sit in the corridor outside the classroom, waiting. In that waiting time, I kept working on RaccoonX.

From DBCheck to RaccoonX, this project has never had a proper development cycle. The laptop sat in the corridor of the therapy center, my phone provided the hotspot, and between sessions I answered an issue or fixed an inspection query. When class ended, I closed the laptop and took him home. After he fell asleep, I opened it again to build and release.

Twenty-two database types, 839 inspection rules — that is an ordinary father holding on in the gaps of an ordinary life.

People ask why I keep building open source. There is no grand reason. If I can do something useful, I try to do it well: save a colleague one late night, catch a problem a little earlier, make a repetitive task a little simpler. Technology cannot solve everything in life, but it can make some things easier.

Life has taught me too: everyone carries something unseen. We only ever see a small part of someone else's life, so judge less and understand more.

So I want to use RaccoonX to ask one small thing: **please pay attention to children with autism, and to the families behind them.** A patient wait, a kind word, a welcoming glance can spare a family one awkward moment and give them a little warmth. I also hope society offers these families more practical support: easier access to therapy, room for caregivers to rest, and space for every child to grow at their own pace.

RaccoonX will remain open source under the Apache License 2.0, and the community edition stays free and open source. Thank you to everyone who starred the repo, filed an issue, contributed code, or simply used it — you made a solitary effort feel shared.

Some problems do not yield to urgency, and some roads have no shortcut. My son is growing, and so is the code.

**May every star be seen.**
**May every family guarding a star be understood, and never have to walk alone.**

— Jack Ge, Creator and Maintainer of RaccoonX

---

**Author:** [Jack Ge](https://github.com/fiyo)
**Project:** RaccoonX — formerly DBCheck
**Website:** https://raccoonx.cn/
**Email:** [sdfiyon@gmail.com](mailto:sdfiyon@gmail.com)
