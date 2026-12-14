# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""在线版本更新及历史数据无损升级模块（#update）。

子模块划分
----------
- ``version_checker``：GitHub Releases 版本检测（正式/预览双渠道、
  本地缓存、后台定期检测线程），仿照 app.py 公告拉取模式；
- ``store``：升级历史持久化（``<DATA_DIR>/update_history.json``，
  原子写、只追加、保留最近 200 条）；
- ``upgrader``：升级编排（预检 → 下载 → SHA256 校验 → 一致性备份 →
  派生独立升级工作进程 → 主进程延迟退出）；
- ``upgrade_worker``：独立升级工作进程（``web_ui.py --upgrade-worker``
  分发入口）：等主进程退出 → 写 MONITOR 心跳 → 备份程序文件 → 解压
  新版本（不动 DATA_DIR）→ 重启 → 健康检查 → 失败回滚；
- ``routes``：``/api/update/*`` REST 接口（读接口需登录，写接口需管理员）。

设计红线（与需求文档对齐）
--------------------------
1. 默认只自动**检测**，绝不自动升级；升级必须由管理员显式触发；
2. 升级前强制一致性备份（``data_manager.backup_data``），备份失败即中止；
3. 升级只替换程序文件，``DATA_DIR``（数据根）绝不覆盖/删除/重置；
4. 任何一步失败都回滚到升级前的程序文件并重启旧版本；
5. 离线环境保留手动上传官方发行包入口（``POST /api/update/upload``）。
"""