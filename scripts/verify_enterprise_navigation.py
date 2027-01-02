# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""企业级导航菜单及界面布局优化 — 静态回归断言。

背景：按企业级数据库运维管理平台的产品逻辑，对左侧导航菜单重新分类为
10 个一级分类，并增加分类展开折叠、菜单快速搜索、品牌区域独立隐藏、
图标模式、恢复默认布局等交互；不改变任何业务功能与路由。

覆盖：
  [1] 原有 49 个功能入口（nav-item id）全部保留，零删除；
  [2] 10 个一级分类结构、顺序与成员归属正确；
  [3] 新增交互元素（品牌区按钮 / 搜索框 / 布局重置按钮）存在；
  [4] 企业级导航 JS 函数与统一菜单配置 NAV_MENU_CONFIG 存在且与 DOM 一致；
  [5] RBAC 权限过滤机制（loadVisibleMenus / MERGE_HIDDEN / data-rbac-follow）保留；
  [6] 9 种语言的 i18n 键完整（13 个新键 + 2 个复用键）；
  [7] Jinja 条件渲染（rules_available / pro_available）保留；
  [8] 后端菜单单一数据源 seed.py menus_data 未被本次改动破坏。

只读检查，不触碰 data/，不写任何文件。

运行：python scripts/verify_enterprise_navigation.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web_templates" / "index.html"

PASSES = []
FAILS = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    mark = "PASS" if ok else "FAIL"
    line = "[%s] %s" % (mark, name)
    if detail and not ok:
        line += " -> " + detail
    print(line)


def read_index():
    return INDEX.read_text(encoding="utf-8")


def sidebar_html(html):
    """截取 <aside class="sidebar"> 到 </aside> 的侧边栏片段。"""
    m = re.search(r'<aside class="sidebar".*?</aside>', html, re.S)
    return m.group(0) if m else ""


def nav_items_in_order(sidebar):
    """按 DOM 顺序返回 nav-item id 列表。"""
    return re.findall(r'<div class="nav-item[^"]*"[^>]*id="(nav-[a-z0-9-]+)"', sidebar)


def sections_in_order(sidebar):
    """按 DOM 顺序返回 (data-navgroup, i18n键) 列表。"""
    return re.findall(
        r'<div class="nav-section" data-navgroup="([a-z_]+)" data-i18n="([\w.]+)"',
        sidebar)


def main():
    html = read_index()
    sidebar = sidebar_html(html)

    print("=== [1] 原有功能入口完整保留 ===")
    baseline_ids = [
        "nav-home", "nav-datasources", "nav-oracle-client", "nav-plugin-market",
        "nav-monitor-screen", "nav-sla", "nav-monitor-slow", "nav-monitor-conn",
        "nav-wizard", "nav-server-inspect", "nav-scheduler", "nav-intelligence",
        "nav-twin", "nav-reports", "nav-server-history", "nav-diag-history",
        "nav-trend", "nav-run-log", "nav-awr", "nav-dm8-offline",
        "nav-fleet", "nav-baseline-config", "nav-server-thresholds", "nav-rules",
        "nav-disaster-recovery", "nav-data-management", "nav-online-update",
        "nav-sql-audit", "nav-sql-editor", "nav-remote-shell", "nav-autonomy",
        "nav-xinchuang", "nav-ai", "nav-rag", "nav-doc-kb", "nav-bicqa",
        "nav-schema-dict", "nav-workflow", "nav-workflow-task", "nav-flow",
        "nav-inspection-template", "nav-report-template", "nav-user-management",
        "nav-notifier", "nav-apikey", "nav-subscription", "nav-shares",
        "nav-donate", "nav-license",
    ]
    present = nav_items_in_order(sidebar)
    missing = [i for i in baseline_ids if i not in present]
    check("49 个原有菜单项全部存在", not missing, "缺失: %s" % missing)
    dup = [i for i in set(present) if present.count(i) > 1]
    check("无重复菜单项 id", not dup, "重复: %s" % dup)

    print("\n=== [2] 10 个一级分类结构 ===")
    expect_sections = [
        ("workspace", "webui.nav_group_workspace"),
        ("assets", "webui.nav_group_assets"),
        ("monitor_alert", "webui.nav_group_monitor_alert"),
        ("inspection_diag", "webui.nav_group_inspection_diag"),
        ("change", "webui.nav_group_change"),
        ("backup_dr", "webui.nav_group_backup_dr"),
        ("ai_ops", "webui.nav_group_ai_ops"),
        ("automation", "webui.nav_group_automation"),
        ("reports_templates", "webui.nav_group_reports_templates"),
        ("system", "webui.nav_section_system"),
    ]
    actual_sections = sections_in_order(sidebar)
    check("分类数量与顺序正确",
          [(k, i) for k, i in actual_sections] == expect_sections,
          "实际: %s" % actual_sections)

    expect_members = {
        "workspace": ["nav-home"],
        "assets": ["nav-datasources", "nav-oracle-client", "nav-plugin-market"],
        "monitor_alert": ["nav-monitor-screen", "nav-sla", "nav-monitor-slow",
                          "nav-monitor-conn", "nav-notifier"],
        "inspection_diag": ["nav-wizard", "nav-server-inspect", "nav-scheduler",
                            "nav-twin", "nav-reports", "nav-server-history",
                            "nav-diag-history", "nav-trend", "nav-run-log",
                            "nav-awr", "nav-dm8-offline"],
        "change": ["nav-sql-audit", "nav-sql-editor", "nav-remote-shell",
                   "nav-autonomy", "nav-xinchuang", "nav-vulnerability"],
        "backup_dr": ["nav-disaster-recovery", "nav-data-management"],
        "ai_ops": ["nav-intelligence", "nav-ai", "nav-rag", "nav-doc-kb",
                   "nav-bicqa", "nav-schema-dict"],
        "automation": ["nav-workflow", "nav-workflow-task", "nav-flow"],
        "reports_templates": ["nav-inspection-template", "nav-report-template",
                              "nav-fleet", "nav-baseline-config",
                              "nav-server-thresholds", "nav-rules"],
        "system": ["nav-user-management", "nav-apikey", "nav-shares",
                   "nav-subscription", "nav-online-update", "nav-donate",
                   "nav-license"],
    }
    # 按 DOM 出现顺序把每个 nav-item 归属到其前方最近的 nav-section
    tokens = re.findall(
        r'<div class="nav-section"[^>]*data-navgroup="([a-z_]+)"[^>]*>'
        r'|<div class="nav-item[^"]*"[^>]*id="(nav-[a-z0-9-]+)"[^>]*>', sidebar)
    current = None
    actual_members = {}
    for sec_key, item_id in tokens:
        if sec_key:
            current = sec_key
            actual_members[current] = []
        elif item_id and current:
            actual_members[current].append(item_id)
    member_ok = True
    member_detail = []
    for gkey, expect in expect_members.items():
        actual = actual_members.get(gkey, [])
        if actual != expect:
            member_ok = False
            member_detail.append("%s: 期望%s 实际%s" % (gkey, expect, actual))
    check("各分类成员及排序正确", member_ok, "; ".join(member_detail))

    print("\n=== [3] 新增交互元素 ===")
    check("品牌区独立折叠按钮存在", 'id="brand-collapse-btn"' in sidebar)
    check("品牌区按钮绑定 toggleBrandArea", 'onclick="toggleBrandArea()"' in sidebar)
    check("菜单搜索框存在", 'id="nav-search-input"' in sidebar)
    check("搜索框绑定 filterNavMenus", 'oninput="filterNavMenus(this.value)"' in sidebar)
    check("布局重置按钮存在", 'id="nav-layout-reset"' in sidebar)
    check("重置按钮绑定 resetNavLayout", 'onclick="resetNavLayout()"' in sidebar)
    check("分类头可键盘操作（role/tabindex/aria）",
          sidebar.count('role="button" tabindex="0" aria-expanded=') >= 10,
          "数量: %d" % sidebar.count('role="button" tabindex="0" aria-expanded='))

    print("\n=== [4] 导航 JS 与统一菜单配置 ===")
    js_funcs = ["toggleNavGroup", "navGroupKey", "initNavGroups",
                "navExpandGroupOfActiveItem", "filterNavMenus", "navSearchKey",
                "navSearchIconClick", "toggleBrandArea", "restoreBrandArea",
                "resetNavLayout", "validateNavMenuConfig", "initEnterpriseNav",
                "navSectionOfItem", "navReadJson", "navWriteJson"]
    missing_fn = [f for f in js_funcs if ("function %s(" % f) not in html]
    check("企业级导航 JS 函数齐全", not missing_fn, "缺失: %s" % missing_fn)
    check("NAV_MENU_CONFIG 统一配置存在", "const NAV_MENU_CONFIG" in html)
    check("showPage 集成自动展开分类", "navExpandGroupOfActiveItem()" in html)
    # NAV_MENU_CONFIG 的分组键与 DOM data-navgroup 一致
    cfg_keys = re.findall(r"\{ key: '([a-z_]+)', i18nKey:", html)
    check("NAV_MENU_CONFIG 分组键与 DOM 一致",
          cfg_keys == [k for k, _ in expect_sections],
          "配置: %s" % cfg_keys)
    # 配置中声明的菜单码均有对应 DOM 菜单项
    cfg_codes = re.findall(r"\{ code: '([a-z0-9-]+)'", html)
    no_dom = [c for c in cfg_codes if ("nav-" + c) not in present]
    check("配置中菜单码均有 DOM 对应", not no_dom, "缺失: %s" % no_dom)
    # 持久化键
    check("分类展开状态持久化键", "dbcheck_nav_expanded" in html)
    check("品牌区状态持久化键", "dbcheck_brand_collapsed" in html)
    check("侧边栏折叠持久化键保留", "dbcheck_sidebar_collapsed" in html)

    print("\n=== [5] RBAC 权限机制保留 ===")
    check("loadVisibleMenus 存在", "async function loadVisibleMenus()" in html)
    check("MERGE_HIDDEN 过滤保留", "MERGE_HIDDEN[code]" in html)
    check("MERGE_LEADS 可见性判定保留", "MERGE_LEADS[code]" in html)
    check("data-rbac-follow 别名机制保留", 'data-rbac-follow' in html)
    check("后端菜单接口路径不变", "/api/um/user/menus" in html)
    check("搜索过滤不跳过 RBAC 隐藏项",
          "el.style.display === 'none'" in html)

    print("\n=== [6] 9 语言 i18n 键完整 ===")
    lang_vars = {"zh": "ZI", "zh_tw": "ZH_TW", "en": "EN", "de": "DE",
                 "es": "ES", "fr": "FR", "ja": "JA", "ko": "KO", "ru": "RU"}
    new_keys = [
        "webui.nav_group_workspace", "webui.nav_group_assets",
        "webui.nav_group_monitor_alert", "webui.nav_group_inspection_diag",
        "webui.nav_group_backup_dr", "webui.nav_group_ai_ops",
        "webui.nav_group_automation", "webui.nav_group_reports_templates",
        "webui.nav_search_ph", "webui.nav_group_toggle",
        "webui.nav_layout_reset", "webui.brand_collapse_tip",
        "webui.brand_expand_tip",
    ]
    reused_keys = ["webui.nav_group_change", "webui.nav_section_system"]
    i18n_ok = True
    i18n_detail = []
    for lang, var in lang_vars.items():
        f = ROOT / "i18n" / ("%s.py" % lang)
        if not f.exists():
            i18n_ok = False
            i18n_detail.append("%s: 文件缺失" % lang)
            continue
        content = f.read_text(encoding="utf-8")
        miss = [k for k in new_keys + reused_keys if ('"%s"' % k) not in content]
        if miss:
            i18n_ok = False
            i18n_detail.append("%s 缺: %s" % (lang, miss))
    check("13 新键 + 2 复用键 × 9 语言", i18n_ok, "; ".join(i18n_detail))

    print("\n=== [7] Jinja 条件渲染保留 ===")
    check("rules_available 条件保留", "{% if rules_available %}" in sidebar)
    check("pro_available 条件保留", "{% if pro_available %}" in sidebar)
    check("版本徽章条件保留", "{% if edition == 'professional' %}" in sidebar)

    print("\n=== [8] 后端菜单单一数据源未破坏 ===")
    seed = (ROOT / "modules" / "user_management" / "seed.py").read_text(
        encoding="utf-8")
    # 仅提取 menus_data 的四元组 (code, i18n键, parent=0, sort)，避免误匹配
    # roles_data / permissions 等非菜单元组
    seed_codes = re.findall(
        r"\(\s*'([a-z0-9-]+)',\s*'[\w.-]+',\s*0,\s*\d+\s*\)", seed)
    # 每个后端菜单码要么有同名 nav-item，要么是已知别名/特例
    alias_map = {
        "inspection-config": "nav-inspection-template",
        "user-management": "nav-user-management",
    }
    # 后端独有菜单码（无独立侧边栏入口，历史行为保持不变）：
    # about — 关于页入口由用户菜单承载，不占侧边栏菜单位
    exempt_codes = {"about"}
    no_entry = []
    for code in seed_codes:
        if code in exempt_codes:
            continue
        if code in [p.replace("nav-", "") for p in present]:
            continue
        if code in alias_map and alias_map[code] in present:
            continue
        no_entry.append(code)
    check("后端菜单码均有前端入口", not no_entry, "缺失: %s" % no_entry)

    print("\nRESULT: %d PASS / %d FAIL" % (len(PASSES), len(FAILS)))
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
        sys.exit(1)


if __name__ == "__main__":
    main()