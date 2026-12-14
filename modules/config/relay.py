# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""官方云中继接入配置 —— 中继地址的唯一配置出口。

- ``OFFICIAL_RELAY_URL``：官方中继服务地址。备案期走 IP + ``/relay`` 前缀；
  备案通过后改为正式域名（同步更新小程序后台的合法域名与 nginx 反代）。
  选「官方中继」时由后端直接读取本值，**不下发到浏览器、界面不展示**。
- ``SELF_RELAY_ENABLED``：是否开放自建中继。中继服务是独立仓库、独立部署，
  私有化部署包未随社区版交付前保持 False；开放时只需把本值改为 True，
  前端选项与后端校验会自动生效，无需再改 UI。

本模块只放常量、不依赖 Flask / 第三方库，打包时随 Python 模块一并冻结，
不存在额外 JSON 资源文件需要随 exe/镜像分发的问题。
"""

OFFICIAL_RELAY_URL = "https://123.249.38.153/relay"

# 当前仅支持官方中继；自建中继选项在界面上可见但提交会被明确拒绝。
SELF_RELAY_ENABLED = False
