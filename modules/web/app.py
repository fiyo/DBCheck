# coding: utf-8
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
RaccoonX Web UI - Flask 应用
数据库巡检工具 Web 界面
"""
# gevent monkey patch 必须放在所有 import 之前
# import gevent.monkey
# gevent.monkey.patch_all()

from modules.core.paths import PROJECT_ROOT
import os, sys, platform, threading, datetime, json, uuid, time, re, random, sqlite3, secrets
import signal
import traceback
import logging
import io
from pathlib import Path

# ── B 方案：会话/JWT 密钥默认每次启动随机生成（进程级稳定）──────────
# 重启后旧 Flask 会话 cookie 与 JWT 均失效 → 必须重新登录。
# 生产环境可设环境变量 DBCheck_SECRET_KEY / JWT_SECRET 固定密钥
# （多实例/集群部署时必须一致，否则互不相认）。
_auto_secret_keys = []
if not os.environ.get('DBCheck_SECRET_KEY'):
    os.environ['DBCheck_SECRET_KEY'] = secrets.token_hex(32)
    _auto_secret_keys.append('DBCheck_SECRET_KEY')
if not os.environ.get('JWT_SECRET'):
    os.environ['JWT_SECRET'] = secrets.token_hex(32)
    _auto_secret_keys.append('JWT_SECRET')
if _auto_secret_keys:
    # 反向代理/容器场景的登录掉线高频根因：未固定密钥 → 重启即失效。
    # 这里只在自动生成时提示，显式设置后完全静默，不改变任何行为语义。
    print(
        '[SECURITY] 未设置 ' + ' / '.join(_auto_secret_keys) +
        '，已自动生成随机值：进程重启后所有会话与 JWT 将失效（需重新登录）。'
        ' 生产/集群部署请在环境变量中固定这两个值，且各实例保持一致。',
        flush=True,
    )

# 全局基础目录（开发模式用 __file__，PyInstaller 打包后用 exe 目录）
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = str(PROJECT_ROOT)

# ── 确保项目根目录在 sys.path（支持各种启动方式）──────────────────
_script_dir = BASE_DIR
if _script_dir not in sys.path:
    sys.path.insert(0, _script_dir)

# 旧路径一次性迁移（幂等；仅当检测到遗留旧路径时触发，异常降级不阻断启动）
from modules.core import paths
# 巡检配置库统一走中央路径（paths 为纯路径模块，无循环导入风险）。
# 切勿用 BASE_DIR 拼 data/inspection.db：frozen 下 BASE_DIR=<exe>，
# 而真实运行时数据目录是 <exe>/_internal/data。
from modules.core.paths import INSPECTION_DB
paths.ensure_migrated()

from flask import Flask, request, jsonify, render_template, Response, send_file, make_response, session
from modules.config.version import __version__, EDITION
from modules.core.brand import (PRODUCT_NAME_EN, PRODUCT_NAME_ZH, PRODUCT_FULL_NAME,
                                PRODUCT_FULL_NAME_ZH, PRODUCT_TAGLINE_EN)
from flask_socketio import SocketIO, emit, join_room, leave_room
import socket
from i18n import t as _t

# Oracle 连接测试纯函数（已抽离至独立模块）：测试连接子进程与主进程共用，
# 避免子进程 import 整个 Flask 应用触发 Redis/调度器/保活线程等副作用。
from modules.oracle_conn_test import (
    _find_oracle_client_lib_dir,
    _normalize_oracle_dsn,
    _ct_oracle_pro,
)


# ── 启动 Banner（与 CLI 保持一致：仅图案 + 版权信息，不含菜单）──────
# Web 端不需要 CLI 的菜单行，因此统一复用 modules.core.banner 的图案与品牌名，
# 图案下方补充版本 / 版权 / 许可证信息。
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"
DIM = "\033[2m"


def _enable_ansi() -> None:
    """Windows 旧终端开启 ANSI 颜色支持（失败静默降级为无色输出）。"""
    try:
        import ctypes
        if os.name == "nt":
            ctypes.windll.kernel32.SetConsoleMode(
                ctypes.windll.kernel32.GetStdHandle(-11), 7)
    except Exception:
        pass


def _print_startup_banner() -> None:
    """打印 Web UI 启动 Banner：RaccoonX ASCII 图案 + 版权信息。

    必须是 main() 内的第一段控制台输出（早于下方插件加载日志），
    与 CLI 先显示 banner 的行为保持一致。
    注：web_ui.py 在 import 阶段会先打印若干初始化日志，
    故 banner 实际出现在这些导入日志之后、main() 业务日志之前。
    GBK 等窄编码控制台下 █ / ╗ 等字符可能无法编码，
    此时回退为 errors='replace' 的安全输出，绝不因此中断启动。
    """
    _enable_ansi()
    from modules.core.banner import PRODUCT_NAME_EN, banner_art
    banner = f"""
{CYAN}{BOLD}{banner_art()}{RESET}
{CYAN}{BOLD}{PRODUCT_NAME_EN} {__version__} ({EDITION}){RESET}
{DIM}Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>{RESET}
{DIM}Licensed under Apache-2.0 · https://github.com/fiyo/DBCheck{RESET}
"""
    try:
        print(banner)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or 'ascii'
        print(banner.encode(enc, errors='replace').decode(enc))


# ── GBase 8s JDBC 支持（jaydebeapi 需要 JAVA_HOME）─────────────────
_GBASE_JAVA_CANDIDATES = [
    os.environ.get('JAVA_HOME', ''),
    'C:\\Program Files\\Java\\jdk-11',
    'C:\\Program Files\\Java\\jdk-17',
    'C:\\Program Files\\Java\\jdk-1.8',
    'C:\\Program Files\\Eclipse Adoptium\\jdk-11',
    'C:\\Program Files\\Eclipse Adoptium\\jdk-17',
]
for _j in _GBASE_JAVA_CANDIDATES:
    if _j and os.path.isdir(_j):
        os.environ['JAVA_HOME'] = _j
        _jvm_dir = os.path.join(_j, 'bin', 'server')
        if os.path.isdir(_jvm_dir):
            os.environ['PATH'] = _jvm_dir + os.pathsep + os.environ.get('PATH', '')
        break
# ───────────────────────────────────────────────────────────────────────

# ── 延迟导入调度器和通知器（避免循环依赖）─────────────────────
_scheduler = None

def _get_scheduler():
    global _scheduler
    if _scheduler is None:
        from modules.web.scheduler import get_scheduler
        _scheduler = get_scheduler()
    return _scheduler

# ── i18n key 翻译辅助（供任务函数/API 函数共用）────────────────────
_I18N_MAP = {
    'report.risk_high': '高风险', 'report.risk_mid': '中风险', 'report.risk_low': '低风险',
    'report.risk_suggest': '建议', 'report.risk_suggestion': '建议',
    'report.risk_dba': 'DBA',
    'report.risk_tablespace': '表空间',
    'report.risk_ts_high': '表空间使用率过高', 'report.risk_ts_mid': '表空间使用率偏高',
    'report.risk_invalid_obj': '无效对象', 'report.risk_invalid_desc': '存在无效对象',
    'report.risk_locked': '账户锁定', 'report.risk_locked_desc': '存在锁定账户',
    'report.risk_alert': 'Alert日志错误', 'report.risk_alert_desc': '近7天存在错误日志',
    'report.risk_fix_ts': '查询表空间使用情况',
    'report.risk_fix_alert': '检查Alert日志具体内容',
    'report.risk_fix_locked': '查看锁定账户',
    'report.risk_fix_sql': '修复 SQL',
    'report.severity_high': '高', 'report.severity_mid': '中', 'report.severity_low': '低',
    'report.health_excellent': '优秀', 'report.health_good': '良好',
    'report.health_fair': '一般', 'report.health_attention': '需关注',
}
def _tr(s):
    """翻译 i18n key（如 report.risk_high → 高风险），非 key 原样返回"""
    if not s: return ''
    return _I18N_MAP.get(s, s)

def _parse_report_filename(name: str):
    """从报告文件名提取 db_type, host, label"""
    mapping = [
        ('MySQL巡检报告_', 'mysql'),
        ('TDSQL-C MySQL巡检报告_', 'tdsqlc_mysql'),
        ('PostgreSQL巡检报告_', 'postgresql'),
        ('Oracle巡检报告_', 'oracle'),
        ('DM8巡检报告_', 'dm'),
        ('达梦巡检报告_', 'dm'),
        ('SQLServer巡检报告_', 'sqlserver'),
        ('TiDB巡检报告_', 'tidb'),
        ('IvorySQL巡检报告_', 'ivorysql'),
        ('HaloDB巡检报告_', 'halodb'),
        ('YashanDB巡检报告_', 'yashandb'),
        ('GBase 8s巡检报告_', 'gbase'),
    ]
    name_no_ext = name.replace('.docx', '')
    for prefix, db_type in mapping:
        if name.startswith(prefix):
            rest = name_no_ext[len(prefix):]  # e.g. "192.168.42.220_ORACLE19_20260517212935"
            # ts 是末尾14位数字
            parts = rest.rsplit('_', 1)
            if len(parts) == 2 and len(parts[1]) == 14 and parts[1].isdigit():
                middle = parts[0]  # "192.168.42.220_ORACLE19"
                sub = middle.split('_', 1)
                host = sub[0]
                label = sub[1] if len(sub) > 1 else ''
                return db_type, host, label
            # 无法解析 ts，至少返回 host
            idx = rest.find('_')
            if idx > 0:
                host = rest[:idx]
                return db_type, host, ''
            return db_type, '', ''
    return '', '', ''


def _sync_delete_trend_for_report(filename: str):
    """删除报告时同步删除对应的趋势数据（若无剩余报告）"""
    try:
        from modules.inspection.analyzer import HistoryManager
        script_dir = BASE_DIR
        hm = HistoryManager(script_dir)
        reports_dir = str(paths.REPORTS_DIR)

        db_type, host, label = _parse_report_filename(filename)
        if not db_type or not host:
            return

        # 查找匹配的实例
        instances = hm.list_instances()
        matched = []
        for inst in instances:
            if inst.get('db_type') == db_type and inst.get('host') == host:
                if not label or inst.get('label') == label:
                    matched.append(inst)
        if not matched:
            return

        # 检查该实例是否还有剩余报告
        for inst in matched:
            inst_key = inst.get('key', '')
            inst_label = inst.get('label', '')
            has_report = False
            if os.path.isdir(reports_dir):
                for f in os.listdir(reports_dir):
                    if f.endswith('.docx') and not f.startswith('~$'):
                        dt, h, lb = _parse_report_filename(f)
                        if dt == db_type and h == host:
                            if not inst_label or lb == inst_label:
                                has_report = True
                                break
            if not has_report:
                hm.delete_instance(inst_key)
    except Exception:
        pass

# async_mode 决定：默认 gevent；未装 gevent 时回退 threading（保证本地也能跑）。
# 允许通过启动参数 --async-mode <mode> 覆盖——开发期指定 threading 可规避 gevent
# 接管 SIGINT 导致的 Ctrl+C 失效（详见 main() 信号处理说明）。
# 注意：socketio 在模块导入时即创建（下方 SocketIO(...)），故参数须在导入期从
# sys.argv 解析，不能等 main() 解析。
_ALLOWED_ASYNC_MODES = ('gevent', 'threading', 'eventlet', 'asgi')


def _resolve_async_mode():
    try:
        import gevent  # noqa: F401
        _gevent_ok = True
    except ImportError:
        _gevent_ok = False
    default = 'gevent' if _gevent_ok else 'threading'

    override = None
    try:
        _args = sys.argv[1:]
        if '--async-mode' in _args:
            _i = _args.index('--async-mode')
            if _i + 1 < len(_args):
                override = _args[_i + 1].strip().lower()
    except Exception:
        override = None

    if not override:
        return default
    if override not in _ALLOWED_ASYNC_MODES:
        print(f"[警告] 未知 --async-mode '{override}'，回退为 {default}")
        return default
    if override == 'gevent' and not _gevent_ok:
        print("[警告] 指定 gevent 但未安装，回退 threading")
        return 'threading'
    return override


_socketio_async_mode = _resolve_async_mode()
socketio = SocketIO(cors_allowed_origins='*', async_mode=_socketio_async_mode)

# ── 强制退出机制（Ctrl+C / 关闭窗口 必杀，独立于 gevent/Python signal） ──
import threading as _shutdown_threading
import time as _shutdown_time

_CTRL_HANDLER_KEEPALIVE = None  # 模块级保活 Win32 回调，防止被 GC 回收后失效

# 活跃子进程表（巡检/测试连接子进程）：主进程 Ctrl+C / os._exit 前必须整树杀掉，
# 否则 JVM 子进程变孤儿继续占用资源/端口（表现为「进程结束不掉/重启端口被占」）。
# 登记表抽到 modules.core.proc_registry：定时巡检调度器（modules.web.scheduler）
# 也会 spawn JVM 巡检子进程，两边共用一张表才能在退出时清干净（#64）。
_ACTIVE_PROCS: set = set()
_ACTIVE_PROCS_LOCK = _shutdown_threading.Lock()


def _hard_exit():
    """C 层立即终止整个进程（含所有后台/非 daemon 线程）。

    等价于关闭终端窗口，干净且不阻塞——这是解决 Ctrl+C 无反应的最终手段。
    """
    os._exit(0)


def _stop_background_collectors():
    """退出前停掉所有后台采集器与调度器（#64）。

    这些线程都是 daemon=True，进程退出时本就会随之结束；这里显式停止是为了
    ① 让「关闭前取消运行中巡检」的逻辑真正生效（否则巡检 JVM 子进程会残留）；
    ② 让采集状态在退出瞬间是干净的，便于排查。

    重要：只操作**已存在**的实例，绝不走懒加载 getter——
    调度器的懒加载 getter 会 new 出一个 SchedulerManager 并 start APScheduler +
    恢复持久化任务，等于「退出时反而把调度器启动起来」。

    任何异常都不允许阻断退出。
    """
    # 1) 调度器：先取消正在执行的巡检（会 kill 其 JVM 子进程）
    try:
        from modules.web import scheduler as _sch_mod
        _inst = getattr(_sch_mod, '_scheduler', None)
        if _inst is not None:
            _inst.shutdown()
    except Exception:
        pass
    # 2) 实时监控采集循环
    try:
        from modules.monitor import engine as _eng_mod
        _eng = getattr(_eng_mod, '_monitor_engine', None)
        if _eng is not None:
            _eng.stop()
    except Exception:
        pass
    # 3) 大屏采样器
    try:
        from modules.monitor import screen_metrics as _scr_mod
        _scr = getattr(_scr_mod, '_screen_collector', None)
        if _scr is not None:
            _scr.stop()
    except Exception:
        pass
    # 4) 宿主指标采集器（APScheduler + 采集器标志位）
    try:
        sched = globals().get('_monitor_sched')
        if sched is not None and sched.running:
            sched.shutdown(wait=False)
    except Exception:
        pass
    try:
        from modules.pro import metrics_collector as _mc_mod
        _collector = getattr(_mc_mod, '_collector', None)
        if _collector is not None:
            _collector.running = False
    except Exception:
        pass
    # 5) 统一采集器（唯一采集循环）。前面 2)/3) 经旧类委托调用 stop 是
    #    幂等的，这里再从模块变量兜一次，保证任何初始化顺序下都能停干净。
    try:
        from modules.monitor import unified_collector as _uc_mod
        _uc = getattr(_uc_mod, '_unified_collector', None)
        if _uc is not None:
            _uc.stop()
    except Exception:
        pass


def _request_shutdown(sig=None, frame=None):
    """请求关闭：先停采集器与调度器、再清理活跃子进程（防孤儿 JVM），最后立即强制退出。

    清理环节异常绝不允许阻断退出——Ctrl+C 场景下 os._exit(0) 是唯一
    必达目标（子进程残留最坏由系统回收，而进程不退是用户最痛的点）。
    """
    try:
        _stop_background_collectors()
    except Exception:  # noqa: BLE001
        pass
    try:
        _kill_active_subprocesses()
    except Exception:  # noqa: BLE001
        pass
    _hard_exit()


def _kill_active_subprocesses():
    """整树杀掉所有活跃子进程（巡检/测试连接 JVM 子进程）。

    主进程走 os._exit(0) 强杀时不会触发任何清理钩子，若巡检子进程
    （jdbc_inspection_cli，含 JVM）还在跑会变孤儿残留。这里在退出前
    显式 kill，避免「Ctrl+C 后进程看似没退干净 / 重启端口被占」。

    走公共登记表（modules.core.proc_registry），因此定时巡检调度器
    spawn 的子进程同样在清理范围内（#64）。
    """
    try:
        from modules.core.proc_registry import kill_all
        kill_all()
    except Exception:  # noqa: BLE001
        pass
    # 兼容旧表（若有其它模块仍直接往 _ACTIVE_PROCS 塞）
    if not _ACTIVE_PROCS:
        return
    with _ACTIVE_PROCS_LOCK:
        _procs = list(_ACTIVE_PROCS)
    for _p in _procs:
        try:
            if _p.poll() is None:
                _kill_process_tree(_p)
        except Exception:  # noqa: BLE001
            pass
    # 处理完毕：从注册表移除（含已退出的项，避免残留）
    with _ACTIVE_PROCS_LOCK:
        for _p in _procs:
            _ACTIVE_PROCS.discard(_p)


def _signal_handler(sig, frame):
    """处理 Ctrl+C / Ctrl+Break / SIGTERM：立即强制退出。

    严禁调用任何会 import 模块或 join 线程的清理逻辑（如 unload_all_plugins），
    否则 Ctrl+C 会“看似无效”。这里只做极简强制退出。
    本函数定义在模块级，供主线程周期性重注册使用。
    """
    try:
        print(f"\n\n[主程序] 收到退出信号 {sig}，正在强制退出...")
    except Exception:
        pass
    _request_shutdown()


def _install_python_signals():
    """在主线程注册 Python 标准信号处理器 → os._exit(0)。

    必须在主线程调用（signal.signal 仅主线程可用）。
    gevent/flask-socketio 在运行期可能覆盖 C 层 SIGINT 处理器，
    故由主线程等待循环周期性重注册以持续抢回退出入口。
    """
    try:
        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)
        if platform.system().lower() == 'windows':
            signal.signal(signal.SIGBREAK, _signal_handler)
    except (ValueError, OSError):
        pass


def _console_ctrl_handler(ctrl_type):
    """Windows 控制台 Ctrl+C / Ctrl+Break / 关闭窗口 事件处理器（在独立 OS 线程中运行）。"""
    _request_shutdown()
    return True


def _register_console_ctrl_handler():
    """注册 / 重注册 Windows 控制台级 Ctrl+C 处理器（OS 层，绕开 gevent/Python signal 接管）。

    先移除旧的再添加新的，保证幂等、不产生重复项；
    后注册者 LIFO 顺序下「最先被调用」，从而始终优先于服务自身注册的 handler。
    """
    global _CTRL_HANDLER_KEEPALIVE
    if platform.system().lower() != 'windows':
        return
    try:
        import ctypes
        import ctypes.wintypes
        _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        _CTRL_CB = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.DWORD)
        if _CTRL_HANDLER_KEEPALIVE is not None:
            try:
                _kernel32.SetConsoleCtrlHandler(_CTRL_HANDLER_KEEPALIVE, False)
            except Exception:
                pass
        cb = _CTRL_CB(_console_ctrl_handler)
        _kernel32.SetConsoleCtrlHandler(cb, True)
        _CTRL_HANDLER_KEEPALIVE = cb  # 模块级保活，绝不被 GC
    except Exception:
        pass


def _ctrl_keepalive_loop():
    """持续保活：每 2 秒重注册 Windows 控制台 Ctrl handler，确保本 handler
    在 LIFO 顺序中始终排最前（最先被调用）。这是解决「刚启动能停、运行一阵后
    停不了」的关键——socketio/gevent 在运行期可能再次注册控制台 handler，
    将其挤到我们前面；周期性重注册可保证我们永远抢占最前位置。"""
    while True:
        try:
            _shutdown_time.sleep(2)
            _register_console_ctrl_handler()
        except Exception:
            pass


def _start_ctrl_keepalive():
    """启动控制台 Ctrl handler 持续保活线程（daemon，不阻塞退出）。"""
    try:
        _shutdown_threading.Thread(target=_ctrl_keepalive_loop, daemon=True).start()
    except Exception:
        pass


# ── Git Bash / MSYS2 兜底：stdin 监听（SetConsoleCtrlHandler 在伪终端下无效）──
# 根因：Git Bash(mintty/MSYS2) 里 `python web_ui.py` 启动的是【原生 Windows 进程】，
# 它的 stdin/stdout 是 MSYS2 管道而非 Windows 控制台。于是：
#   - mintty 的 Ctrl+C 走 MSYS2 的模拟信号体系，无法投递给原生子进程；
#   - Windows 的 SetConsoleCtrlHandler 因为根本没有真实控制台事件而永不触发；
#   - 主线程也就收不到 SIGINT，_signal_handler / _console_ctrl_handler 全部落空。
# 兜底做法：直接从 fd 0 读原始字节，收到 ETX(0x03，即 Ctrl+C 的原始字符) 或
# FS(0x1c，Ctrl+\) 即强杀；读到 EOF（终端被关闭 / 管道断开）同样强杀。
_STDIN_WATCHDOG_GRACE_SEC = 3.0  # EOF 宽限期：启动即 EOF 视为非交互式重定向，不退出
_STDIN_KILL_BYTES = (b'\x03', b'\x1c')  # Ctrl+C / Ctrl+\


def _stdin_is_watchable():
    """判断 stdin 是否值得监听（交互式终端或 MSYS2 伪终端）。

    返回 False 的典型场景：stdin 被重定向到文件 / NUL、PyInstaller 无控制台
    窗口模式、stdin 不可用——这些情况下监听毫无意义且可能误杀，必须跳过。
    """
    try:
        stdin = getattr(sys, 'stdin', None)
        if stdin is None:
            return False
        if stdin.fileno() != 0:
            return False
    except Exception:
        return False
    try:
        if stdin.isatty():
            return True
    except Exception:
        pass
    # Git Bash 下原生 python 的 stdin 是管道，isatty() 为 False；
    # 但 MSYSTEM（MINGW64/MINGW32/MSYS）会被子进程继承，可据此判定为伪终端。
    return bool(os.environ.get('MSYSTEM'))


def _stdin_watchdog_loop():
    """阻塞读取 fd 0 的原始字节流，捕获 Ctrl+C 字符或 EOF → 强制退出。

    只读不写，不消费任何业务输入（本程序无 input() 交互），因此不影响功能。
    任何异常都视为"stdin 不可用"，安静地结束本线程，绝不影响服务运行。
    """
    started_at = _shutdown_time.monotonic()
    while True:
        try:
            chunk = os.read(0, 1)
        except Exception:
            return  # stdin 已失效（被关闭/无控制台），放弃监听即可
        if not chunk:
            # EOF：终端窗口被关闭或管道断开 → 强杀，避免残留进程占用 5003 端口。
            # 但启动瞬间就 EOF 说明 stdin 本就是重定向/空设备，此时不能退出。
            if _shutdown_time.monotonic() - started_at < _STDIN_WATCHDOG_GRACE_SEC:
                return
            _request_shutdown()
            return
        if chunk in _STDIN_KILL_BYTES:
            try:
                print("\n\n[主程序] 检测到 Ctrl+C（终端输入），正在强制退出...")
            except Exception:
                pass
            _request_shutdown()
            return


def _start_stdin_watchdog():
    """启动 stdin 退出监听线程（daemon，不阻塞退出）。非交互式环境自动跳过。"""
    if not _stdin_is_watchable():
        return
    try:
        _shutdown_threading.Thread(target=_stdin_watchdog_loop, daemon=True).start()
    except Exception:
        pass


def _signal_rearm_loop():
    """gevent 协程循环：周期性重装 Python 层 SIGINT/SIGTERM 处理器。

    gevent hub 与 flask-socketio 在运行期可能改写 C 层信号处理器，把退出入口
    夺走。本协程运行在【主线程的 hub】上，故 signal.signal() 合法可用；每 2 秒
    抢回一次，保证 Ctrl+C 始终指向 _signal_handler → os._exit(0)。
    """
    while True:
        try:
            gevent.sleep(2)
            _install_python_signals()
        except Exception:
            return


def _start_signal_rearm():
    """在 gevent 模式下派生信号重装协程（hub 启动后自动开始运行）。"""
    if _socketio_async_mode != 'gevent':
        return
    try:
        gevent.spawn(_signal_rearm_loop)
    except Exception:
        pass

# ── 本地模块 ──────────────────────────────────────────────
try:
    import modules.entrypoints.main_mysql as main_mysql
    import modules.entrypoints.main_pg as main_pg
    import modules.entrypoints.main_dm as main_dm
    import modules.entrypoints.main_oracle_full as main_oracle_full
    import modules.entrypoints.main_sqlserver as main_sqlserver
    import modules.entrypoints.main_tidb as main_tidb
    import modules.entrypoints.main_ivorysql as main_ivorysql
    import modules.entrypoints.main_halodb as main_halodb
    import modules.entrypoints.main_kingbase as main_kingbase
except ImportError:
    main_mysql = main_pg = main_dm = main_oracle_full = main_sqlserver = main_tidb = main_ivorysql = main_halodb = None

# 静态资源已收口到 assets/web/（阶段5：原 web_templates 下的 static/、icons/ 及各 png/ico/js 等）。
# 因 static_url_path='/'，前端所有绝对引用（/static/...、/icons/...、/xxx.png 等）自动映射到 static_folder 根。
app = Flask(__name__, template_folder=str(PROJECT_ROOT / 'web_templates'), static_folder=str(PROJECT_ROOT / 'assets' / 'web'), static_url_path='/')
# 会话密钥取自环境变量 DBCheck_SECRET_KEY（已在启动时为未设置的情况种入进程级随机值）。
# 重启后旧会话 cookie 失效，需重新登录；生产可固定该环境变量保持登录态。
app.config['SECRET_KEY'] = os.environ['DBCheck_SECRET_KEY']

# ── 反向代理子路径（context path）支持 ──────────────────────────────────
# 场景：Nginx 用 location /raccoonx/ { proxy_pass http://127.0.0.1:5003/; }
# 带尾斜杠自动剥前缀。后端 194 个路由与 static_url_path='/' 都无需改动，
# ctx 只用于前端拼 URL 前缀；ctx='' 时与直连部署完全一致（零回归）。
def _normalize_context_path(raw):
    """归一化前缀：必须以 / 开头、不以 / 结尾、禁止 .. 穿越与控制字符。

    返回 '' 表示根路径部署。
    """
    raw = (raw or '').strip()
    if not raw or raw == '/':
        return ''
    if not raw.startswith('/'):
        raw = '/' + raw
    raw = raw.rstrip('/')
    if '..' in raw or any(ord(ch) < 32 for ch in raw):
        return ''
    if not all(ch.isalnum() or ch in '/-._~' for ch in raw):
        return ''
    return raw


_CTX_CFG_CACHE = {'key': None, 'value': ''}


def _platform_context_path():
    """读平台配置 dbc_config.json 的 context_path。

    带 (mtime, size) 缓存：保存后即时生效，无需重启进程；读失败一律降级 ''。
    """
    try:
        cfg_path = paths.DBC_CONFIG_PATH
        st = os.stat(cfg_path)
        key = (st.st_mtime_ns, st.st_size)
        if _CTX_CFG_CACHE['key'] == key:
            return _CTX_CFG_CACHE['value']
        with open(cfg_path, 'r', encoding='utf-8-sig') as f:
            cfg = json.load(f)
        value = _normalize_context_path(str(cfg.get('context_path') or ''))
        _CTX_CFG_CACHE['key'], _CTX_CFG_CACHE['value'] = key, value
        return value
    except Exception:
        return ''


def _forwarded_prefix():
    """当前请求的 X-Forwarded-Prefix（归一化）；无请求上下文时返回 ''。"""
    try:
        from flask import has_request_context
        if has_request_context():
            return _normalize_context_path(request.headers.get('X-Forwarded-Prefix') or '')
    except Exception:
        pass
    return ''


def _resolve_context_path():
    """解析外部访问前缀；返回 '' 表示根路径部署。

    优先级：
      1) 环境变量 DBCHECK_CONTEXT_PATH > APPLICATION_ROOT > SCRIPT_NAME
         —— 兼容旧部署，也是配错时的逃生通道（DBCHECK_CONTEXT_PATH=/ 强制回根）；
         显式设置时接管全部决策，不再回退平台配置/请求头。
      2) 平台配置 context_path —— 仅当请求带 X-Forwarded-Prefix 且值匹配时生效。
         直连 5003 不带该头仍按根路径工作，避免误配把整站锁死。
      3) DBCHECK_TRUST_XFP=1 时信任 X-Forwarded-Prefix（旧行为）。
    """
    raw = (os.environ.get('DBCHECK_CONTEXT_PATH')
           or os.environ.get('APPLICATION_ROOT')
           or os.environ.get('SCRIPT_NAME') or '').strip()
    if raw:
        return _normalize_context_path(raw)
    cfg_ctx = _platform_context_path()
    hdr = _forwarded_prefix()
    if cfg_ctx:
        return cfg_ctx if hdr == cfg_ctx else ''
    if os.environ.get('DBCHECK_TRUST_XFP') == '1':
        return hdr
    return ''


def ctx_url(path):
    """根相对路径加 context path 前缀；ctx 为空时原样返回（直连零回归）。"""
    if not path or not path.startswith('/'):
        return path
    try:
        ctx = _resolve_context_path()
    except Exception:
        ctx = ''
    return (ctx + path) if ctx else path


@app.context_processor
def _inject_ctx():
    """所有 render_template 自动获得 ctx 与 ctx_url。"""
    try:
        ctx = _resolve_context_path()
    except Exception:
        ctx = ''
    return {'ctx': ctx, 'ctx_url': ctx_url}


# 环境变量固定前缀时同步 session cookie path，避免同域多实例串会话
try:
    _boot_ctx = _resolve_context_path()
    if _boot_ctx:
        app.config['SESSION_COOKIE_PATH'] = _boot_ctx
except Exception:
    pass
# ── 反向代理感知（双层 Nginx / LB 场景）────────────────────────────
# 未启用时 Flask 只能看到直连 socket 的 http + 127.0.0.1，代理后的 scheme/host
# 全部失真：X-Forwarded-Proto 不参与 cookie / 重定向判定，双层代理下极易掉登录。
# DBCHECK_PROXY_TRUST = 信任的代理层数（默认 1，双层 Nginx 设 2；直连暴露设 0 关闭）。
# 只接管 x_for / x_proto：Host 头本身已是真实域名，不启用 x_host 以免被伪造污染。
try:
    _proxy_trust = int(os.environ.get('DBCHECK_PROXY_TRUST', '1') or 1)
except (TypeError, ValueError):
    _proxy_trust = 1
if _proxy_trust > 0:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=_proxy_trust, x_proto=_proxy_trust, x_host=0, x_port=0, x_prefix=0)
# 模板自动重载：开发/迭代阶段避免 Flask 缓存旧版 index.html，修改前端后无需重启进程即可生效
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['EXPLAIN_TEMPLATE_LOADING'] = False
socketio.init_app(app)

# ── 统一监控采集器：单一循环 + 统一时序存储 ───────────────────
# 改造前这里会拉起三条互不相干的常驻循环：
#   MetricsCollector.tick（APScheduler 30s）/ MonitorEngine（10s）/
#   ScreenCollector（15s），三套存储互不相通，且 MonitorEngine 每条 SQL
#   各建一条连接 → 单实例 30s 内 10~20 次握手。
# 现在全系统只有 UnifiedCollector 一条 15s 循环：每实例一次建连（或一次
# JDBC 批量子进程），四组 SQL 共用同一条连接，一次写帧到 UnifiedStore。
# 三个旧类降级为只读投影适配器，所有 API / 前端 / socketio 契约不变。
_monitor_started = False
_monitor_sched = None       # 关停段读取该变量；已不再有 APScheduler
try:
    from modules.monitor.unified_collector import (
        UnifiedCollector, set_unified_collector)
    # get_collector 是模块级全局名，被 /api/pro/metrics/* 与
    # screen_metrics._read_host_series 等读取方直接使用，必须继续导入。
    from modules.pro.metrics_collector import (
        MetricsCollector, get_collector, set_collector)
    _uc = UnifiedCollector(socketio=socketio)
    set_unified_collector(_uc)
    # 首页 / 大屏宿主读取方拿到的仍是 MetricsCollector，但它的 store 直接
    # 指向统一存储，且不再自行调度或建连。
    _collector = MetricsCollector(socketio=None, store=_uc.store)
    set_collector(_collector)
    _uc.start()
    _monitor_started = True
    print('[monitor] 统一监控采集器已启动（间隔 %ds，单一循环）'
          % _uc.interval, flush=True)
except Exception as _mon_e:
    print('[monitor] 采集器启动失败: %s' % _mon_e, flush=True)


@app.route('/api/pro/metrics/summary')
def api_pro_metrics_summary():
    """所有实例的最新指标快照概览（供前端实时监控区初始化）。"""
    from modules.pro import get_instance_manager
    c = get_collector()
    im = get_instance_manager()
    out = []
    try:
        for inst in im.get_all_instances(mask_password=True):
            iid = inst.get('id') or inst.get('instance_id')
            latest = c.store.get_latest(iid) if c else {}
            skip = ('instance_id', 'name', 'db_type', 'ts', 'available',
                    'latency_ms', 'status', 'error', 'deep_error')
            out.append({
                'instance_id': iid,
                'name': inst.get('name'),
                'db_type': inst.get('db_type'),
                'host': inst.get('host'),
                'port': inst.get('port'),
                'available': latest.get('available'),
                'latency_ms': latest.get('latency_ms'),
                'status': latest.get('status'),
                'metrics': {k: v for k, v in latest.items() if k not in skip},
                'error': latest.get('error') or latest.get('deep_error'),
                'last_ts': latest.get('ts'),
            })
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)[:200], 'instances': []})
    return jsonify({'ok': True, 'running': bool(c and c.running), 'instances': out})


@app.route('/api/pro/metrics/<instance_id>')
def api_pro_metrics_detail(instance_id):
    """单个实例的近期快照序列（供图表回填历史）。"""
    c = get_collector()
    limit = request.args.get('limit', 120, type=int)
    if not c:
        return jsonify({'ok': False, 'msg': 'collector not started', 'series': []})
    try:
        series = c.store.get_recent(instance_id, limit)
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)[:200], 'series': []})
    return jsonify({'ok': True, 'instance_id': instance_id, 'series': series})


@app.before_request
def _enforce_grayscale():
    import datetime as _dt
    now = _dt.datetime.now()
    g = now.month == 5 and 19 <= now.day <= 21
    from flask import g as _flask_g
    _flask_g._grayscale = g


@app.before_request
def _remember_base_url():
    """记录浏览器实际访问的基础地址，供后台定时任务生成可访问的报告分享链接。

    后台调度器没有请求上下文，无法得知用户是通过哪个地址访问 Web UI 的；
    这里把最近一次请求的 host（如 http://10.51.1.230:5003）保存到 app.config，
    调度器生成分享链接时优先使用它，避免自动探测到错误的网卡地址。

    注意：本机回环地址（localhost / 127.x / ::1）**不能记录**。管理员在服务器
    本机用 localhost 打开一次 Web UI，若被记住，后续所有通知邮件里的报告链接
    都会变成 http://localhost:5003/share/...，收件人在其它电脑上打开只会指向
    自己的机器。此类请求直接跳过，让链接基址回退到 LAN IP 自动探测或显式配置。
    """
    try:
        from flask import request as _req
        url = (_req.host_url or '').rstrip('/')
        if not url:
            return
        from modules.notify import is_loopback_url
        if is_loopback_url(url):
            return
        app.config['REMEMBERED_BASE_URL'] = url
    except Exception:
        pass


@app.after_request
def _inject_grayscale(response):
    from flask import g as _flask_g
    if not getattr(_flask_g, '_grayscale', False):
        return response
    if 'text/html' not in response.content_type:
        return response
    body = response.get_data(as_text=True)
    inject_css = '''
<style id="grayscale-enforce">
  body { filter: grayscale(100%) !important; }
  button[onclick*="toggleTheme"] { pointer-events: none !important; opacity: 0.5 !important; }
</style>
'''
    if '</head>' in body:
        body = body.replace('</head>', inject_css + '\n</head>', 1)
    response.set_data(body)
    response.headers['Content-Length'] = len(response.get_data())
    return response

def _verify_agreement_integrity():
    import hashlib, base64, re, os, json, datetime
    # Apache / community 文案哈希集合
    _H_C = {
        "68414d8168619c5d5c315a94ea6efd16c64935efe9a76b7ba169f7baa3b32457",
        "79d7de3fc9ba834dc69b76513f0f62bf0fa4a5e3491b28f363590a9cf49683fa",
        "aed50ad76e3761e55641c6cb973397d1acc3db01cbb4989886385415ff7dfe84",
    }
    # Proprietary / professional 文案哈希集合
    _H_P = {
        "529f397bf4e575409a55973abb5241995bdc68d1b92ddab675353aebc1113211",
        "99ba9245b30f43d72c29f6b4ab6b108f0b3849394e2c884a3b8ef93762dd120e",
        "3196cf07f6d8379855d0884ab440afb56d8f5aa0a0e18e82390d9c62f073b0af",
    }
    _KEY = "x9K#pL2mQvR7tBnW"
    _C = "mqPrzMjDEoX80Lem/q3SzZ6ay8XFx9fl4VYWdTcqCzQTGaK69Km4zbT73d/a7Irv1d7Rp5PMvorr3LeIwaT58p+4+8bK6tTF8JPuuJfC47HlmK2PzqSQxrXJ/NHg+4jf7t7smJnVlo7R9LqYw6fe3ZG+xsb+09bQzZ7SspPY6r/Wh6ON0aiN8Lbjy9jIzojL1N/Es5foiInq87aK6KrD8Z+d8czMwNrQ/pLpgZD547L3lq2O06mK1bnJwt/Vzo3X+g=="
    _M1 = "HFwtAy8pXAs+BDFSKyUcNgFKKEIcKQ=="
    _M2 = "H0sqWgMvUwE0XmMHRGdH"
    def _d(s):
        x = base64.b64decode(s); kb = _KEY.encode()
        return bytes(c ^ kb[i % len(kb)] for i, c in enumerate(x)).decode('utf-8')
    def _h(t):
        return hashlib.sha256(t.encode('utf-8')).hexdigest()
    def _warn():
        try:
            print("\n" + "="*60)
            print(_d(_C))
            print("="*60 + "\n")
        except Exception:
            pass
        try:
            _blk = str(PROJECT_ROOT)
            _lf = os.path.join(_blk, 'data', 'agreement_violation.json')
            os.makedirs(os.path.dirname(_lf), exist_ok=True)
            _n = 1
            if os.path.exists(_lf):
                try:
                    with open(_lf, 'r', encoding='utf-8') as _f:
                        _n = int(json.load(_f).get('count', 0)) + 1
                except Exception:
                    _n = 1
            with open(_lf, 'w', encoding='utf-8') as _f:
                json.dump({'count': _n, 'last': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}, _f, ensure_ascii=False, indent=2)
        except Exception:
            pass
    try:
        _blk = str(PROJECT_ROOT)
        _tpl = os.path.join(_blk, 'web_templates', 'index.html')
        _self = open(__file__, 'r', encoding='utf-8', errors='ignore').read()
        _ok = True

        # 1) 授权数组校验：优先匹配社区版 var _a_oss，其次专业版 var _a
        _arr_found = False
        if os.path.exists(_tpl):
            _src = open(_tpl, 'r', encoding='utf-8', errors='ignore').read()
            _m = re.search(r'var\s+_a_oss\s*=\s*\[(.*?)\];', _src, re.S) \
              or re.search(r'var\s+_a\s*=\s*\[(.*?)\];', _src, re.S)
            if _m:
                _arr_found = True
                _got = set()
                for _s in re.findall(r'"([A-Za-z0-9+/=]+)"', _m.group(1)):
                    try:
                        _got.add(_h(base64.b64decode(_s).decode('utf-8')))
                    except Exception:
                        pass
                if not (_H_C.issubset(_got) or _H_P.issubset(_got)):
                    _ok = False

        # 2) 开源社区版未内置专有协议 blob（index.html 无 var _a / var _a_oss）。
        #    此时改为校验「纪念日强制灰度」设计是否保留——这才是真正要守护的红线。
        #    若灰度强制逻辑被移除，才判定为条款被破坏。
        if not _arr_found:
            if not ('def _enforce_grayscale' in _self
                    and 'def _inject_grayscale' in _self
                    and '19 <= now.day <= 21' in _self):
                _ok = False

        # 3) 自身守卫标记必须存在
        if _d(_M1) not in _self or _d(_M2) not in _self:
            _ok = False
        if not _ok:
            _warn()
    except Exception:
        pass

# ── REST API v1 ─────────────────────────────────────────────
from modules.web.api import api_v1, _ADMIN_TOKEN
app.register_blueprint(api_v1)

# ── 在线版本更新（#update：检测/升级/历史/离线上传/部署指引）────────────
# 默认仅检测、绝不自动升级；升级须管理员显式触发。注册失败降级继续，
# 不影响主应用启动（与订阅/公告模块同模式）。
try:
    from modules.update.routes import update_bp
    from modules.update import upgrader as _update_upgrader
    _update_upgrader.register_shutdown_hook(_request_shutdown)  # 优雅退出交接
    app.register_blueprint(update_bp)
except Exception as _update_e:  # noqa: BLE001
    print(f"[update] 在线更新模块注册失败（降级继续）: {_update_e}", flush=True)

# ── 数据库漏洞风险检测（独立菜单，只读版本/补丁风险提示）────────────
try:
    from modules.vulnerability.routes import vuln_bp
    app.register_blueprint(vuln_bp)
except Exception as _vuln_e:  # noqa: BLE001
    print(f"[vulnerability] 漏洞检测模块注册失败（降级继续）: {_vuln_e}", flush=True)

# ── 智能诊断中心（自专业版同步，社区常显）──
from modules.intelligence.views import intelligence_bp
app.register_blueprint(intelligence_bp)

# ── 手机端订阅 P0：节点身份、订阅绑定页与出站 relay agent ──
from modules.web.subscription_api import subscription_bp
app.register_blueprint(subscription_bp)
try:
    from modules.user_management import identity as _node_identity
    _id_snap = _node_identity.verify_upgrade_snapshot(__version__)
    if not _id_snap.get('ok'):
        print('[identity][WARN] 升级前后节点身份不一致: %s' % _id_snap.get('msg'), flush=True)
except Exception as e:
    print(f'[identity][WARN] 节点身份自检跳过（不阻断启动）: {e}', flush=True)
# relay agent 只在订阅开启且配置中继地址时主动出站；默认关闭时对本地功能零影响。
try:
    from modules.user_management import relay_agent as _relay_agent
    _relay_agent.start_agent_thread()
except Exception as e:
    # 不写共享 stdout：巡检任务同进程并发，print 会混入巡检日志。
    logging.getLogger('dbcheck.monitor.relay_agent').warning(
        '后台线程启动跳过（不阻断启动）: %s', e)

def get_admin_token():
    return _ADMIN_TOKEN

# 全局任务状态
tasks = {}

# RAG 管理器全局单例
_rag_manager = None

# AI 聊天会话历史（key: session_id, value: list of {role, content}）
_chat_sessions = {}
_CHAT_HISTORY_LIMIT = 20  # 每个会话最多保留 20 条消息

# ── 用户认证 ───────────────────────────────────────────────
from modules.web.auth import init_default_user, register_auth_routes
init_default_user()
register_auth_routes(app)

# ── RBAC 用户管理模块注册 ──────────────────────────────────
try:
    from modules.user_management.routes.auth_routes import auth_bp as um_auth_bp
    from modules.user_management.routes.user_routes import user_bp as um_user_bp
    from modules.user_management.routes.role_routes import role_bp as um_role_bp
    from modules.user_management.routes.menu_routes import menu_bp as um_menu_bp

    app.register_blueprint(um_auth_bp)
    app.register_blueprint(um_user_bp)
    app.register_blueprint(um_role_bp)
    app.register_blueprint(um_menu_bp)

    # RBAC 登录页面
    @app.route('/um/login')
    def um_login_page():
        from flask import render_template
        resp = make_response(render_template('user_management/login.html',
                                   product_name=PRODUCT_NAME_EN,
                                   product_name_zh=PRODUCT_NAME_ZH,
                                   product_full_name=PRODUCT_FULL_NAME,
                                   product_full_name_zh=PRODUCT_FULL_NAME_ZH,
                                   product_tagline=PRODUCT_TAGLINE_EN))
        # 禁止缓存登录页，避免浏览器复用旧模板导致登录回跳循环
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
        return resp

    # RBAC 系统管理页面
    @app.route('/um/admin')
    @app.route('/um/')
    @app.route('/um')
    def um_admin_page():
        from flask import render_template
        return render_template('user_management/admin.html')

    # 初始化 RBAC 种子数据（仅首次）
    def _init_rbac_seed():
        import os
        seed_flag = str(paths.PRO_DATA_DIR / '.rbac_seeded')
        if not os.path.exists(seed_flag):
            try:
                from modules.user_management.seed import init_seed_data
                init_seed_data()
                with open(seed_flag, 'w') as f:
                    f.write('1')
            except Exception as e:
                print(f"  [WARN] RBAC 种子数据初始化失败: {e}")

    _init_rbac_seed()
    print("  [OK] RBAC 用户管理模块已加载")
except ImportError as e:
    print(f"  [WARN] RBAC 用户管理模块加载失败: {e}")

# ── 账号安全闸门（集中式 before_request：旧会话失效 + 强制改密拦截）──
# fail-open 设计：注册失败/运行异常均不阻断主应用。
# 应急停用：环境变量 DBCHECK_ACCOUNT_SECURITY=0。
try:
    from modules.user_management.security_gate import register_security_gate
    register_security_gate(app)
except Exception as e:
    print(f"  [WARN] 账号安全闸门加载失败（已跳过，不影响主流程）: {e}")

# ── Pro 专业版 Web 扩展点（专业版注册 flow，社区 no-op；与 main 逐字节一致）──
from modules.pro import register_web_extensions
register_web_extensions(app)

# ── 容灾备份（autobackup 引擎，in-process）──────────────────
try:
    from modules.user_management.seed import sync_menus
    sync_menus()
except Exception as e:
    print(f"  [WARN] 菜单同步失败: {e}")

try:
    from modules.web.api import register_disaster_recovery
    register_disaster_recovery(app)
    print("  [OK] 容灾备份模块已加载（autobackup）")
except Exception as e:
    print(f"  [WARN] 容灾备份模块加载失败: {e}")

# ── SQL 审核（内置模块 MVP1：解析 + 规则 + 评分，不执行）──
try:
    from modules.sqlaudit import register_sql_audit
    register_sql_audit(app)
    print("  [OK] SQL 审核模块已加载")
except Exception as e:
    print(f"  [WARN] SQL 审核模块加载失败: {e}")

# ── DocKB 官方文档知识库（内置模块，AI 诊断参考数据源）──
try:
    from modules.doc_kb import register_doc_kb
    register_doc_kb(app)
    print("  [OK] DocKB 官方文档知识库已加载")
except Exception as e:
    print(f"  [WARN] DocKB 模块加载失败: {e}")

# ── 工具函数 ───────────────────────────────────────────────
def _ts():
    return datetime.datetime.now().strftime('%H:%M:%S')

def escHtml(s):
    if s is None: return ''
    return (str(s)
        .replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
        .replace('"','&quot;').replace("'",'&#39;'))

def get_task(task_id: str) -> dict:
    """获取任务信息"""
    return tasks.get(task_id)

def format_bytes(n):
    try:
        n = int(n)
        for u in ['B','KB','MB','GB','TB']:
            if n < 1024: return f"{n:.1f}{u}"
            n /= 1024
        return f"{n:.1f}PB"
    except: return str(n)

def get_reports():
    reports_dir = str(paths.REPORTS_DIR)
    reports = []
    # 读取 pro_history.db 中的风险统计，key 为报告文件名
    risk_map = {}
    try:
        import sqlite3
        pro_db = str(paths.PRO_DATA_DIR / 'pro_history.db')
        if os.path.isfile(pro_db):
            conn = sqlite3.connect(pro_db)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='inspection_history'")
            if cursor.fetchone():
                cursor.execute("SELECT report_path, auto_analyze, health_score, risk_count, risk_level FROM inspection_history")
                for row in cursor.fetchall():
                    report_path, auto_analyze_json, health_score, risk_count, risk_level = row
                    if report_path:
                        fname = os.path.basename(report_path)
                        high = mid = low = 0
                        if auto_analyze_json:
                            try:
                                import json as _json
                                items = _json.loads(auto_analyze_json)
                                for it in items:
                                    lvl = str(it.get('col4', '') or it.get('col2', ''))
                                    if '高' in lvl or 'high' in lvl.lower():
                                        high += 1
                                    elif '中' in lvl or 'mid' in lvl.lower():
                                        mid += 1
                                    else:
                                        low += 1
                            except Exception:
                                pass
                        risk_map[fname] = {
                            'high': high, 'mid': mid, 'low': low,
                            'health_score': health_score,
                            'risk_level': risk_level,
                            'auto_analyze': auto_analyze_json
                        }
            conn.close()
    except Exception:
        pass

    # 报告归属的巡检日期：与首页「近一年巡检」日历同源（评分历史 inspect_time），
    # 保证从日历点某一天跳过来时，筛选结果与色块统计口径一致。
    # 老库可能没有 report_path / inspect_time 列，独立 try 兜底，不影响原有风险统计。
    report_date_map = {}
    try:
        import sqlite3 as _sqlite3
        _pro_db = str(paths.PRO_DATA_DIR / 'pro_history.db')
        if os.path.isfile(_pro_db):
            _conn = _sqlite3.connect(_pro_db, timeout=5)
            try:
                _cols = {r[1] for r in _conn.execute("PRAGMA table_info(inspection_history)")}
                if {'report_path', 'inspect_time'} <= _cols:
                    for _rp, _it in _conn.execute(
                            "SELECT report_path, inspect_time FROM inspection_history "
                            "WHERE report_path IS NOT NULL AND inspect_time IS NOT NULL"):
                        _day = str(_it)[:10]
                        if len(_day) == 10 and _day[4] == '-' and _day[7] == '-':
                            report_date_map[os.path.basename(_rp)] = _day
            finally:
                _conn.close()
    except Exception:
        pass

    if os.path.isdir(reports_dir):
        try:
            files = [f for f in os.listdir(reports_dir)
                     if f.endswith('.docx') and not f.startswith('~$')
                     and not f.startswith('服务器巡检_')]
        except Exception:
            files = []
        for f in sorted(files, key=lambda x: os.path.getmtime(os.path.join(reports_dir, x)), reverse=True):
            fp = os.path.join(reports_dir, f)
            try:
                size = os.path.getsize(fp)
                mtime = os.path.getmtime(fp)
            except Exception:
                continue
            db_type = 'DM8' if 'DM8' in f or '达梦' in f else \
                      'Oracle' if 'Oracle' in f else \
                      'PostgreSQL' if 'PG' in f or 'PostgreSQL' in f else 'MySQL'
            stats = risk_map.get(f, {})
            # 日期优先级：评分历史 inspect_time > 文件名内时间戳 > 文件 mtime
            inspect_date = report_date_map.get(f, '')
            if not inspect_date:
                # 报告名常见两种写法：20261114_224918 与 20261114224918
                _ts = re.search(r'(20\d{2})(\d{2})(\d{2})[_-]?\d{6}', f)
                if _ts:
                    inspect_date = '%s-%s-%s' % (_ts.group(1), _ts.group(2), _ts.group(3))
                else:
                    _ts2 = re.search(r'(20\d{2}-\d{2}-\d{2})', f)
                    if _ts2:
                        inspect_date = _ts2.group(1)
            if not inspect_date:
                try:
                    inspect_date = datetime.datetime.fromtimestamp(mtime).strftime('%Y-%m-%d')
                except Exception:
                    inspect_date = ''
            reports.append({
                'name': f, 'size': size, 'mtime': mtime, 'db_type': db_type,
                'date': inspect_date,
                'high': stats.get('high', 0),
                'mid': stats.get('mid', 0),
                'low': stats.get('low', 0),
                'health_score': stats.get('health_score'),
                'risk_level': stats.get('risk_level', ''),
                'auto_analyze': stats.get('auto_analyze', '')
            })
    return {'files': reports}


# ── 远程终端 API ──────────────────────────────────────────

@app.route('/api/shell/instances', methods=['GET'])
def api_shell_instances():
    """返回所有 ssh_enabled=1 的实例列表"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        im = get_instance_manager()
        user = principal_from_session()
        instances = filter_visible(
            user, im.get_all_instances(mask_password=True), 'instance')
        result = []
        for inst in instances:
            if inst.get('ssh_enabled'):
                result.append({
                    'id': inst['id'],
                    'name': inst.get('name', inst['id']),
                    'ssh_host': inst.get('ssh_host', ''),
                    'ssh_port': inst.get('ssh_port', 22),
                    'ssh_user': inst.get('ssh_user', ''),
                })
        return jsonify({'ok': True, 'instances': result})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ── 本地脚本库（纯文件 IO，不触碰 paramiko/gevent，避免钉死 hub）──
_SHELL_SCRIPTS_DIR = paths.DATA_DIR / 'shell_scripts'
_SHELL_SCRIPT_NAME_RE = re.compile(r'^[\w.\-]+$')


def _shell_script_path(name):
    """校验脚本名，拒绝路径穿越；返回 Path 或 None。"""
    if not name or not _SHELL_SCRIPT_NAME_RE.match(name) or name in ('.', '..'):
        return None
    return _SHELL_SCRIPTS_DIR / name


@app.route('/api/shell/scripts', methods=['GET'])
def api_shell_scripts_list():
    try:
        _SHELL_SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
        scripts = [{'name': fp.name, 'size': fp.stat().st_size}
                   for fp in sorted(_SHELL_SCRIPTS_DIR.iterdir())
                   if fp.is_file() and _SHELL_SCRIPT_NAME_RE.match(fp.name)]
        return jsonify({'ok': True, 'scripts': scripts})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/shell/scripts/upload', methods=['POST'])
def api_shell_scripts_upload():
    try:
        f = request.files.get('file')
        if not f or not f.filename:
            return jsonify({'ok': False, 'error': '未选择文件'}), 400
        # Windows 浏览器可能上报完整路径，统一按 basename 处理
        name = os.path.basename(f.filename.replace('\\', '/'))
        if not _shell_script_path(name):
            return jsonify({'ok': False, 'error': '脚本名不合法'}), 400
        _SHELL_SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
        f.save(str(_SHELL_SCRIPTS_DIR / name))
        return jsonify({'ok': True, 'name': name})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/shell/scripts/<name>/content', methods=['GET'])
def api_shell_scripts_content(name):
    try:
        fp = _shell_script_path(name)
        if not fp or not fp.is_file():
            return jsonify({'ok': False, 'error': '脚本不存在'}), 404
        return jsonify({'ok': True, 'content': fp.read_text(encoding='utf-8', errors='replace')})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/shell/scripts/<name>', methods=['DELETE'])
def api_shell_scripts_delete(name):
    try:
        fp = _shell_script_path(name)
        if not fp or not fp.is_file():
            return jsonify({'ok': False, 'error': '脚本不存在'}), 404
        fp.unlink()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


# ── 通用巡检任务（MySQL/PG/TiDB/SQLServer/IvorySQL/DM8） ──
def _web_log_is_console_only(msg):
    """判断一条日志是否仅输出到后端控制台、不推送到前端巡检日志。

    这些内部输出不应出现在 Web UI 的前端巡检日志中，仅留在后端控制台便于排查：
    - 后台采集内部日志 [metrics]
    - 连接状态类日志（连接成功/连接失败，既有规则，本次未改动）
    - 内部调试日志 [DEBUG] 开头（如 AI 诊断前 version 信息、基线检查、章节追加等）
    - AI 诊断框架日志 [AIAdvisor] 开头（RAG 知识库启用/初始化等）
    - 插件加载/注册日志 [Plugin] / [插件] 开头
    - 各 JDBC 插件注册成功提示（含「插件注册成功」，如
      [ClickHouse]/[DB2]/[HGDB]/[Oracle JDBC]/[UXDB]）
    - AI 诊断调用提示（含「正在调用 AI 诊断」，如
      「🤖 正在调用 AI 诊断（ollama / qwen3:8b）...」）
    - 报告生成内部内存监控日志 [Report] 开头（防御性过滤；当前其在拦截器恢复后执行，
      本身不会混入前端，此处一并屏蔽以防未来路径变化）

    注意：正常的巡检进度信息（如 [MySQL] 开始巡检...、📊 开始执行巡检 SQL...、
    🔍 正在进行慢查询深度分析...、✅ 慢查询深度分析完成...、[WARN]/[ERROR]/[INFO] 等）
    不会被上述规则过滤，仍会推送到前端。
    """
    _m = msg.lstrip()
    # 后台采集内部日志
    if _m.startswith('[metrics]'):
        return True
    # 连接成功类日志仅输出到后端控制台（避免刷屏）；连接失败属错误信息，
    # 必须推送到前端巡检日志——巡检失败时用户排查的第一手依据（原规则把
    # 连接失败也过滤，导致「巡检失败却没有任何错误日志」）。
    if '连接成功' in msg:
        return True
    # 内部调试日志
    if _m.startswith('[DEBUG]'):
        return True
    # AI 诊断框架日志
    if _m.startswith('[AIAdvisor]'):
        return True
    # 插件加载/注册日志
    if _m.startswith('[Plugin]') or _m.startswith('[插件]'):
        return True
    # 各 JDBC 插件注册成功提示（[X] 插件注册成功）
    if '插件注册成功' in msg:
        return True
    # AI 诊断调用提示
    if '正在调用 AI 诊断' in msg:
        return True
    # 报告生成内部内存监控日志（防御性）
    if _m.startswith('[Report]'):
        return True
    return False


# ── 中央日志中枢：把巡检 / 诊断等运行日志按分类写入 loghub ──
def _hub_log(msg, category='inspection'):
    """把一条运行日志写入 loghub（带 category 标签）。

    智能分析 / AI 诊断类消息自动归到 ``diagnosis`` 分类，便于「运行日志」页按
    巡检 / 定时巡检 / 智能诊断 / 监控 过滤查看。日志同时仍走原有 task['log'] 与
    socketio 推送（保持巡检面板不变），此处只是额外汇聚到中枢。
    """
    if not msg:
        return
    _cat = category
    if _cat == 'inspection' and ('智能分析' in msg or 'AI 诊断' in msg or msg.startswith('[诊断]')):
        _cat = 'diagnosis'
    try:
        logging.getLogger('dbcheck.' + _cat).info(msg)
    except Exception:
        pass


def run_inspection_task(task_id, db_info, inspector_name, template_id=None, chapter_ids=None):
    """
    通用数据库巡检任务函数
    支持: MySQL, PostgreSQL, TiDB, SQL Server, IvorySQL, DM8
    通过 task_configs 字典配置各数据库类型的差异参数
    """
    db_type = db_info.pop('_db_type', None)
    if not db_type:
        # 兜底：无论是否走 socketio，都必须把任务状态置为 error，
        # 否则前端 pollChatTaskStatus 会无限「正在巡检」。
        _task = tasks.get(task_id)
        if _task is not None:
            _task['status'] = 'error'
            _task['error_msg'] = '缺少数据库类型'
        socketio.emit('error', {'msg': '缺少数据库类型'}, room=task_id)
        return

    # KingbaseES 数据库名修正：若未设置或为 postgres（从 PG 复制而来），则改为 kingbase
    if db_type == 'kingbase':
        _db = db_info.get('database') or ''
        if _db in ('', 'postgres'):
            db_info['database'] = 'kingbase'

    # UXDB 数据库名修正：若未设置或为 postgres（从 PG 复制而来），则改为 uxdb
    if db_type == 'uxdb':
        _db = db_info.get('database') or ''
        if _db in ('', 'postgres'):
            db_info['database'] = 'uxdb'

    # HaloDB 数据库名修正：若未设置或为 postgres（从 PG 复制而来），则改为 halo
    if db_type == 'halodb':
        _db = db_info.get('database') or ''
        if _db in ('', 'postgres'):
            db_info['database'] = 'halo'

    _insp_name = db_info.get('name') or db_info.get('ip') or '?'
    _insp_host = f"{db_info.get('ip')}:{db_info.get('port')}"
    print(f"[巡检] ===== 巡检任务开始：目标 {_insp_name} ({_insp_host}) db_type={db_type} =====\n"
          f"[巡检] 说明：[Monitor] 开头的日志为本系统后台监控独立任务（周期性遍历全部已保存实例），"
          f"并非本次巡检建立连接，请勿误判为串库。", flush=True)

    task_configs = {
        'mysql': dict(
            module_name='main_mysql',
            connect_test=test_mysql_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_mysql',
            filename_key='webui.mysql_report_filename',
            history_db_type='mysql',
            instance_prefix='mysql',
            error_task_name='MySQL',
            log_start_key='webui.log_mysql_start',
            err_module_key='webui.err_mysql_module',
            label_default='unknown',
            db_name_default='mysql',
        ),
        'mariadb': dict(
            module_name='main_mariadb',
            connect_test=test_mariadb_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_mariadb',
            filename_key='webui.mariadb_report_filename',
            history_db_type='mariadb',
            instance_prefix='mariadb',
            error_task_name='MariaDB',
            log_start_key='webui.log_mariadb_start',
            err_module_key='webui.err_mariadb_module',
            label_default='MariaDB',
            db_name_default='mysql',
        ),
        'oceanbase': dict(
            module_name='main_oceanbase',
            connect_test=test_oceanbase_connection,
            connect_test_args=lambda info: [info['ip'], info['port'],
                                            (info['user'] + '@' + info['tenant']) if info.get('tenant') else info['user'],
                                            info['password'], info.get('database', 'sys'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'],
                                        (info['user'] + '@' + info['tenant']) if info.get('tenant') else info['user'],
                                        info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'sys'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_mysql',
            filename_key='webui.oceanbase_report_filename',
            history_db_type='oceanbase',
            instance_prefix='oceanbase',
            error_task_name='OceanBase',
            log_start_key='webui.log_oceanbase_start',
            err_module_key='webui.err_oceanbase_module',
            label_default='OceanBase',
            db_name_default='sys',
        ),
        'pg': dict(
            module_name='main_pg',
            connect_test=test_pg_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'postgres'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'postgres'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_pg',
            filename_key='webui.pg_report_filename',
            history_db_type='pg',
            instance_prefix='pg',
            error_task_name='PostgreSQL',
            log_start_key='webui.log_pg_start',
            err_module_key='webui.err_pg_module',
            label_default='unknown',
            db_name_default='postgres',
        ),
        'tidb': dict(
            module_name='main_tidb',
            connect_test=test_tidb_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'mysql'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_tidb',
            filename_key='webui.tidb_report_filename',
            history_db_type='tidb',
            instance_prefix='tidb',
            error_task_name='TiDB',
            log_start_key='webui.log_tidb_start',
            err_module_key='webui.err_tidb_module',
            label_default='unknown',
            db_name_default='mysql',
        ),
        'sqlserver': dict(
            module_name='main_sqlserver',
            connect_test=test_sqlserver_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'master')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database'), 'label': info.get('name')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_sqlserver',
            filename_key='webui.sqlserver_report_filename',
            history_db_type='sqlserver',
            instance_prefix='sqlserver',
            error_task_name='SQL Server',
            log_start_key='webui.log_sqlserver_start',
            err_module_key='webui.err_sqlserver_module',
            label_default='SQLServer',
            db_name_default='master',
        ),
        # ── SQL Server (JDBC 双轨) —— P1/T-014 ──
        #   与 'sqlserver' 共用 main_sqlserver_dual.getData，按 connection_mode 路由：
        #     - 'odbc'  → main_sqlserver.SQLServerInspector（默认，向后兼容）
        #     - 'jdbc'  → plugins/available/sqlserver_jdbc.MssqlJdbcInspector
        #     - 'auto'  → 优先 JDBC（探测 jar + JPype1），失败回退 ODBC
        #   UI 前端可在「新增 SQL Server 实例」表单中通过 connection_mode 下拉框选择；
        #   后端通过 ssh_info['connection_mode'] 字段透传。
        #   注意：本类型缺省 / 空串一律按 'jdbc' 处理（类型语义即 JDBC，兼容旧实例）；
        #   显式 'jdbc' 时环境不可用会直接报错，不会静默回退 ODBC。
        'sqlserver_jdbc': dict(
            module_name='main_sqlserver_dual',
            connect_test=test_sqlserver_jdbc_connection,
            connect_test_args=lambda info: [
                info['ip'], int(info['port']), info['user'], info['password'],
                info.get('database', 'master'),
                {
                    'connection_mode': info.get('connection_mode') or 'jdbc',
                    'jdbc_url': info.get('jdbc_url', '') or '',
                    'instance_name': info.get('instance_name', '') or '',
                    'encrypt': bool(info.get('encrypt', False)),
                    'trust_server_certificate': bool(info.get('trust_server_certificate', True)),
                },
            ],
            getdata_args=lambda info: ([info['ip'], int(info['port']), info['user'], info['password']],
                                       {
                                           'ssh_info': {
                                               'database': info.get('database', 'master'),
                                               'connection_mode': info.get('connection_mode') or 'jdbc',
                                               'jdbc_url': info.get('jdbc_url', '') or '',
                                               'instance_name': info.get('instance_name', '') or '',
                                               'encrypt': bool(info.get('encrypt', False)),
                                               'trust_server_certificate': bool(info.get('trust_server_certificate', True)),
                                           },
                                           'template_id': template_id,
                                           'connection_mode': info.get('connection_mode') or 'jdbc',
                                           'label': info.get('name'),
                                       }),
            conn_attr='conn',
            smart_analyze='smart_analyze_sqlserver',
            filename_key='webui.sqlserver_jdbc_report_filename',
            history_db_type='sqlserver_jdbc',
            instance_prefix='sqlserver_jdbc',
            error_task_name='SQL Server (JDBC)',
            log_start_key='webui.log_sqlserver_jdbc_start',
            err_module_key='webui.err_sqlserver_jdbc_module',
            label_default='SQLServer-JDBC',
            db_name_default='master',
        ),
        'ivorysql': dict(
            module_name='main_ivorysql',
            connect_test=test_ivorysql_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'ivorysql'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'ivorysql'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_ivorysql',
            filename_key='webui.ivorysql_report_filename',
            history_db_type='ivorysql',
            instance_prefix='ivorysql',
            error_task_name='IvorySQL',
            log_start_key='webui.log_ivorysql_start',
            err_module_key='webui.err_ivorysql_module',
            label_default='unknown',
            db_name_default='ivorysql',
        ),
        'halodb': dict(
            module_name='main_halodb',
            connect_test=test_halodb_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'halo'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'halo'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_pg',
            filename_key='webui.halodb_report_filename',
            history_db_type='halodb',
            instance_prefix='halodb',
            error_task_name='HaloDB',
            log_start_key='webui.log_halodb_start',
            err_module_key='webui.err_halodb_module',
            label_default='unknown',
            db_name_default='halo',
        ),
        'kingbase': dict(
            module_name='main_kingbase',
            connect_test=test_kingbase_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'kingbase'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'kingbase'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_kingbase',
            filename_key='webui.kingbase_report_filename',
            history_db_type='kingbase',
            instance_prefix='kingbase',
            error_task_name='KingbaseES',
            log_start_key='webui.log_kingbase_start',
            err_module_key='webui.err_kingbase_module',
            label_default='unknown',
            db_name_default='kingbase',
        ),
        'dm': dict(
            module_name='main_dm',
            connect_test=test_dm_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('driver_version','')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'db_name': info.get('database', 'DAMENG'),
                                        'driver_version': info.get('driver_version','')}),
            conn_attr='conn_db',
            smart_analyze='smart_analyze_dm',
            filename_key='webui.dm_report_filename',
            history_db_type='dm',
            instance_prefix='dm',
            error_task_name='DM8',
            log_start_key='webui.log_dm_start',
            err_module_key='webui.err_dm_module',
            label_default='DM8',
            db_name_default='DAMENG',
        ),
        'yashandb': dict(
            module_name='main_yashandb',
            connect_test=test_yashandb_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'yashandb'), info.get('driver_version', '')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                       {'ssh_info': {}, 'template_id': template_id, 'database': info.get('database', 'yashandb'),
                                        'driver_version': info.get('driver_version', '')}),
            conn_attr='conn_db',
            smart_analyze='smart_analyze_yashandb',
            filename_key='webui.yashandb_report_filename',
            history_db_type='yashandb',
            instance_prefix='yashandb',
            error_task_name='YashanDB',
            log_start_key='webui.log_yashandb_start',
            err_module_key='webui.err_yashandb_module',
            label_default='YashanDB',
            db_name_default='YASHANDB',
        ),
        'gbase': dict(
            module_name='main_gbase',
            connect_test=test_gbase_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info['user'], info['password'], info.get('database', 'testdb'), info.get('gbase_server_name', 'gbase01'), info.get('driver_version','')],
            getdata_args=lambda info: ([info['ip'], info['port'], info['user'], info['password']],
                                           {'ssh_info': {}, 'template_id': template_id,
                                            'database': info.get('database', 'testdb'),
                                            'gbase_server_name': info.get('gbase_server_name', 'gbase01'),
                                            'driver_version': info.get('driver_version','')}),
            conn_attr='conn_db2',
            smart_analyze='smart_analyze_gbase',
            filename_key='webui.gbase_report_filename',
            history_db_type='gbase',
            instance_prefix='gbase',
            error_task_name='GBase 8s',
            log_start_key='webui.log_gbase_start',
            err_module_key='webui.err_gbase_module',
            label_default='unknown',
            db_name_default='gbase01',
        ),
        'oracle': dict(
            module_name='main_oracle_full',
            connect_test=test_oracle_connection,
            connect_test_args=lambda info: [info['ip'], info['port'], info.get('user', 'sys'), info['password'],
                                            info.get('service_name') or info.get('sid') or info.get('database', 'orcl'),
                                            bool(info.get('sysdba', info.get('user', 'sys').upper() == 'SYS'))],
            getdata_args=lambda info: ([info['ip'], info['port'], info.get('user', 'sys'), info['password']],
                                       {'ssh_info': {}, 'service_name': info.get('service_name'),
                                        'sid': info.get('sid') or info.get('database', 'orcl'),
                                        'sysdba': bool(info.get('sysdba', info.get('user', 'sys').upper() == 'SYS')),
                                        'inspector_name': None, 'desensitize': info.get('desensitize', False),
                                        'template_id': template_id}),
            conn_attr=None,  # Oracle 连接在 single_inspection 内部管理，无需检查 conn_db
            smart_analyze='smart_analyze_oracle',
            filename_key='webui.oracle_report_filename',
            history_db_type='oracle',
            instance_prefix='oracle',
            error_task_name='Oracle',
            log_start_key='webui.log_oracle_start',
            err_module_key='webui.err_oracle_module',
            label_default='ORACLE',
            db_name_default='orcl',
        ),
    }

    emit = socketio.emit
    task = tasks.get(task_id)
    def _emit(event, data):
        msg = data.get('msg', '')
        if msg and task is not None:
            task.setdefault('log', []).append(msg)
        if event == 'log':
            _hub_log(msg, data.get('category', 'inspection'))
        emit(event, data, room=task_id)

    cfg = task_configs.get(db_type)
    if not cfg:
        # 尝试从插件系统加载配置
        try:
            from modules.pluginkit.loader import get_plugin_task_config
            cfg = get_plugin_task_config(db_type)
            if cfg:
                # 插件配置，需要动态导入模块
                import importlib.util
                plugin_path = cfg.get('plugin_path')
                if plugin_path:
                    main_file = cfg.get('main_file', 'main_plugin.py')
                    main_path = os.path.join(plugin_path, main_file)
                    spec = importlib.util.spec_from_file_location(f"plugin_{db_type}", main_path)
                    if spec:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        cfg['module'] = mod
        except Exception as e:
            print(f"[WebUI] 加载插件配置失败: {e}")
        
        if not cfg:
            err_msg = f'不支持的数据库类型: {db_type}'
            if task:
                task['status'] = 'error'
                task['error_msg'] = err_msg
            _emit('error', {'msg': err_msg})
            _emit('done', {'msg': err_msg, 'task_id': task_id})
            print(f"[巡检] ===== 巡检任务结束（失败：不支持类型 {db_type}）=====", flush=True)
            return

    _emit('log', {'msg': _t(cfg['log_start_key']).format(ts=_ts())})
    _emit('inspection_step', {'step': 0, 'msg': _t('webui.log_connecting').format(ts=_ts(), host=db_info['ip'], port=db_info['port'])})

    data = None  # 巡检会话句柄：finally 统一释放，避免异常路径泄漏（#104）
    # #104：手动巡检同样是任务边界，作用域内登记的所有会话（含 Oracle
    # single_inspection 内部的裸连接 + SSH 隧道）在退出时统一释放。
    from modules.inspection.engine import inspection_session_scope
    _session_scope = inspection_session_scope()
    _session_scope.__enter__()
    try:
        # 插件类型：使用动态导入的模块
        if cfg.get('module'):
            mod = cfg['module']
        else:
            # 内置类型：常规导入（entrypoints 包下的 main_* 模块，绝对导入）
            try:
                mod = __import__('modules.entrypoints.' + cfg['module_name'], fromlist=['_'])
            except ModuleNotFoundError as _e:
                raise RuntimeError(
                    '巡检模块缺失：modules.entrypoints.%s（%s）。请确认 DBCheck 安装完整——'
                    '此错误通常是因为部署目录未完整更新（app.py 已含该数据库支持，但 '
                    'modules/entrypoints/ 下对应入口文件缺失），请完整替换安装目录或升级到 '
                    '包含该数据库支持的最新版本。' % (cfg['module_name'], _e)
                )
        
        _emit('log', {'msg': _t('webui.log_connecting').format(ts=_ts(), host=db_info['ip'], port=db_info['port'])})

        ok, ver = cfg['connect_test'](*cfg['connect_test_args'](db_info))
        if not ok:
            raise RuntimeError(_t('webui.err_db_connect').format(ver=ver))
        _emit('log', {'msg': _t('webui.log_connected').format(ts=_ts(), ver=ver)})
        _emit('inspection_step', {'step': 1, 'msg': _t('webui.log_executing_sql').format(ts=_ts())})

        # SSH
        ssh_info = {}
        if db_info.get('ssh_host'):
            ssh_info = {k: db_info[k] for k in ('ssh_host', 'ssh_port', 'ssh_user', 'ssh_password', 'ssh_key_file', 'ssh_key_password', 'ssh_ebpf', 'ssh_tunnel') if k in db_info}

        # MongoDB 专用参数透传到 ssh_info（供插件 getData → MongoConnectionConfig 使用）
        if db_type == 'mongodb':
            for _mk in ('database', 'connect_mode', 'auth_source', 'auth_mechanism',
                        'replica_set', 'tls', 'tls_ca_file', 'tls_cert_key_file',
                        'tls_allow_invalid_certs'):
                if _mk in db_info:
                    ssh_info[_mk] = db_info[_mk]
        # Redis / Redis Cluster 专用参数透传到 ssh_info（供插件 getData 使用）
        if db_type in ('redis', 'redis-cluster'):
            for _mk in ('database', 'seed_nodes'):
                if _mk in db_info:
                    ssh_info[_mk] = db_info[_mk]
        # SQL Server (JDBC) 专用参数透传到 ssh_info（P1/T-014）
        #   - connection_mode: 'odbc' / 'jdbc' / 'auto'，控制 main_sqlserver_dual 路由
        #   - jdbc_url / instance_name / encrypt / trust_server_certificate: JDBC 连接参数
        if db_type == 'sqlserver_jdbc':
            for _mk in ('database', 'connection_mode', 'jdbc_url', 'instance_name',
                        'encrypt', 'trust_server_certificate'):
                if _mk in db_info:
                    ssh_info[_mk] = db_info[_mk]

        # 激活 print 拦截器（需在 getData 之前就激活，因为 Oracle 的日志在 getData 内部产生）
        import builtins as _bi
        _orig_print = _bi.print
        def _web_print(*_a, **_kw):
            _sep = _kw.get('sep', ' ')
            _msg = _sep.join(str(x) for x in _a)
            _msg_clean = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', _msg)
            # 后台采集/内部日志（如 [metrics]）及连接状态日志（连接成功/连接失败）仅输出到后端控制台，不推送到前端巡检日志
            if _msg_clean.strip() and not _web_log_is_console_only(_msg_clean):
                _emit('log', {'msg': _msg_clean})
            _orig_print(*_a, **_kw)
        _bi.print = _web_print

        try:
            # getData
            _pos, _kw = cfg['getdata_args'](db_info)
            if ssh_info:
                _kw['ssh_info'] = ssh_info
            data = mod.getData(*_pos, **_kw)

            # 章节可选：将前端传入的 chapter_ids 注入到检查器实例（兼容所有内置/插件入口）。
            # 内置入口的 CompatWrapper.inspector 与插件引擎均暴露 chapter_ids 属性，
            # collect_data / _render_context / _load_chapters_from_db 已消费该字段：
            #   None        -> 全量巡检（不过滤）
            #   [int, ...]  -> 仅巡检选中章节
            if chapter_ids is not None:
                _insp = getattr(data, 'inspector', None)
                if _insp is None and hasattr(data, 'chapter_ids'):
                    _insp = data
                if _insp is not None and hasattr(_insp, 'chapter_ids'):
                    _insp.chapter_ids = chapter_ids

            if data is None or (cfg['conn_attr'] and getattr(data, cfg['conn_attr'], None) is None):
                raise RuntimeError(_t('webui.err_getdata_none'))

            # AI诊断
            _emit('inspection_step', {'step': 2, 'msg': _t('webui.log_analyzing').format(ts=_ts())})

            context = data.checkdb('builtin')

        finally:
            _bi.print = _orig_print

        if not context:
            raise RuntimeError(_t('webui.err_checkdb_false'))

        if context.get('ai_advice'):
            _emit('log', {'msg': _t('webui.log_ai_done').format(ts=_ts())})
        if task:
            task['ai_advice'] = context.get('ai_advice', '')

        # 生成报告
        _emit('inspection_step', {'step': 3, 'msg': _t('webui.log_generating_report').format(ts=_ts())})
        label_name = db_info.get('name', cfg['label_default'])
        db_name = db_info.get('database') or cfg['db_name_default']

        context['co_name'] = [{'CO_NAME': db_name}]
        context['port'] = [{'PORT': db_info['port']}]
        context['ip'] = [{'IP': db_info['ip']}]

        inspector_nm = db_info.get('inspector_name') or inspector_name or 'Jack'

        reports_dir = str(paths.REPORTS_DIR)
        os.makedirs(reports_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        filename_tmpl = _t(cfg['filename_key'])
        ext_name = filename_tmpl.format(ip=db_info['ip'], name=label_name, ts=timestamp)
        file_name = ext_name + '.docx'
        ofile = os.path.join(reports_dir, file_name)

        if db_info.get('desensitize'):
            from modules.desensitize import apply_desensitization
            context = apply_desensitization(context)

        # ── 插件系统：在生成报告前执行，使插件发现并入统一问题清单 ────────
        # 这样 docx 报告、定时通知、巡检历史、Web UI 智能分析才能看到同一批问题。
        try:
            from modules.pluginkit.core import run_plugin_inspections_for_db
            # 构建 SQL 执行器（使用当前检查器的连接）
            def _exec_plugin_sql(sql):
                cur = getattr(data, 'conn', None)
                if cur is None:
                    try:
                        cur = getattr(data, 'cursor', None)
                    except Exception:
                        pass
                if cur is None:
                    return {"headers": [], "rows": [], "_error": "无可用数据库连接"}
                try:
                    cur.execute(sql)
                    cols = [d[0] for d in cur.description] if cur.description else []
                    rows = [list(r) for r in cur.fetchall()]
                    return {"headers": cols, "rows": rows}
                except Exception as e:
                    return {"headers": [], "rows": [], "_error": str(e)}

            plugin_issues = run_plugin_inspections_for_db(
                cfg['history_db_type'], context, execute_sql=_exec_plugin_sql)
            if plugin_issues:
                _auto = context.get('auto_analyze')
                if not isinstance(_auto, list):
                    _auto = []
                    context['auto_analyze'] = _auto
                _auto.extend([x for x in plugin_issues if isinstance(x, dict)])
                _emit('log', {'msg': f"[插件] {len(plugin_issues)} 个插件发现附加风险"})
        except Exception as e:
            _emit('log', {'msg': f"[插件] 执行跳过: {e}"})

        ofile_result = data.generate_report(ofile, inspector_nm)
        print(f"[DEBUG] generate_report 返回: {ofile_result}")
        print(f"[DEBUG] ofile 路径: {ofile}")
        if ofile_result and os.path.exists(ofile_result):
            print(f"[DEBUG] 文件确实存在，大小: {os.path.getsize(ofile_result)}")
        if not ofile_result:
            # 补充诊断：文件是否存在、目录是否可写，便于定位
            _writable = os.access(reports_dir, os.W_OK)
            print(f"[ERROR] generate_report 返回空 ({ofile_result})；"
                  f"目标路径={ofile}；目录可写={_writable}；"
                  f"文件已存在={os.path.exists(ofile)}")
            raise RuntimeError(_t('webui.err_report_generate'))
        _emit('log', {'msg': _t('webui.log_report_ok').format(fname=file_name)})
        print(f"[REPORT] 报告已生成: {ofile_result}")
        print(f"[REPORT] 文件是否存在: {os.path.exists(ofile_result)}")

        # 智能分析：统一问题汇总口径
        # 与 docx 报告（_append_chapters 内部同样调用 collect_issues）、定时巡检通知
        # （scheduler._collect_issues）、巡检历史（run.py/_record_inspection）共用
        # collect_issues 生成的同一份问题清单，保证四处数量完全一致。
        try:
            _analyzer_mod = __import__('modules.inspection.analyzer', fromlist=['_'])
            auto_analyze = _analyzer_mod.collect_issues(
                cfg['history_db_type'], context, analyzer_fn=cfg['smart_analyze'])
            context['auto_analyze'] = auto_analyze
            context['risk_count'] = len(auto_analyze)
            if task:
                task['auto_analyze'] = auto_analyze
            _emit('log', {'msg': f"[智能分析] 完成，发现 {len(auto_analyze)} 个可优化项"})
        except Exception as e:
            # 即使 analyzer 调用失败，也尝试保留 context 中已有的 auto_analyze
            auto_analyze = context.get('auto_analyze') or []
            context['auto_analyze'] = auto_analyze
            context['risk_count'] = len(auto_analyze)
            if task:
                task['auto_analyze'] = auto_analyze
            _emit('log', {'msg': f"[警告] 智能分析失败: {e}；保留已有 {len(auto_analyze)} 项"})

        # 历史快照
        try:
            from modules.inspection.analyzer import HistoryManager
            hm = HistoryManager(BASE_DIR)
            hm.save_snapshot(
                db_type=cfg['history_db_type'],
                host=db_info['ip'],
                port=db_info['port'],
                label=db_info.get('name', db_info['ip']),
                context=context
            )
        except Exception as e:
            _emit('log', {'msg': f"[警告] 历史快照保存失败: {e}"})

        # 计算评分和风险等级（供前端展示使用）
        risk_count = context.get('risk_count', 0)
        if not risk_count:
            issues = context.get('issues', [])
            risk_count = len(issues) if isinstance(issues, list) else 0

        health_status = context.get('health_status', '')
        if '优秀' in health_status or 'Excellent' in health_status:
            health_score = 100
        elif '良好' in health_status or 'Good' in health_status:
            health_score = 80
        elif '一般' in health_status or 'Fair' in health_status:
            health_score = 60
        elif '需关注' in health_status or 'Attention' in health_status:
            health_score = 40
        else:
            health_score = 100 - min(risk_count * 5, 50)

        if health_score >= 85:
            risk_level = 'healthy'
        elif health_score >= 70:
            risk_level = 'low'
        elif health_score >= 50:
            risk_level = 'medium'
        elif health_score >= 30:
            risk_level = 'high'
        else:
            risk_level = 'critical'

        # 先设置 task['result']，确保前端一定能拿到结果（不受 Pro 记录保存影响）
        if task:
            _aa = task.get('auto_analyze') or []
            _safe_issues = []
            for item in _aa:
                if isinstance(item, dict):
                    _safe_issues.append({
                        'level': _tr(item.get('col2', '')),
                        'description': _tr(item.get('col1', '')),
                        'suggestion': _tr(item.get('col3', '')),
                    })
            task['result'] = {
                'db_type': cfg['history_db_type'],
                'host': db_info['ip'],
                'port': db_info['port'],
                'label': label_name,
                'health_score': health_score,
                'health_status': health_status,
                'risk_count': risk_count,
                'risk_level': risk_level,
                'finished_at': datetime.datetime.now().isoformat(),
                'issues': _safe_issues,
                'report_file': ofile,
                'report_name': file_name,
                'ai_advice': context.get('ai_advice', ''),
            }
            # status 必须在 result 之后设置，避免前端轮询到 done 但 result 还是空的
            task['status'] = 'done'
            task['report_file'] = ofile
            task['report_name'] = file_name
            # report_path 与 report_file 同源（子进程隔离路径的 DONE 行与主进程
            # /api/task_status 都依赖 task['report_path']；此处与 Pro 记录保持一致）。
            task['report_path'] = ofile

        # Pro巡检记录（失败不影响前端结果展示）
        try:
            from modules.pro import get_instance_manager
            im = get_instance_manager()
            # 优先使用数据源ID，便于后续按数据源做协同诊断与历史查询；
            # 兼容旧版手动输入模式（无 datasource_id）时退回到 hash(ip:port)
            task_record = tasks.get(task_id, {})
            datasource_id = task_record.get('datasource_id')
            if datasource_id:
                instance_id = datasource_id
            else:
                import hashlib
                raw = f"{cfg['instance_prefix']}-{db_info['ip']}-{db_info['port']}".encode()
                instance_id = hashlib.md5(raw).hexdigest()[:12]
            im.record_inspection(
                instance_id=instance_id,
                instance_name=label_name,
                db_type=cfg['history_db_type'],
                health_score=health_score,
                risk_count=risk_count,
                risk_level=risk_level,
                report_path=ofile,
                duration=0,
                host=db_info.get('ip', ''),
                auto_analyze=auto_analyze if auto_analyze else []
            )
        except Exception as e:
            _emit('log', {'msg': f"[警告] Pro 巡检记录保存失败: {e}"})

        print(f"[巡检] ===== 巡检任务结束：{_insp_name} ({_insp_host}) db_type={db_type} =====", flush=True)
        _emit('done', {'msg': _t('webui.log_inspection_done').format(ver=ver), 'task_id': task_id,
                       'ai_advice': context.get('ai_advice', '')})
    except Exception as e:
        import traceback
        _tb = traceback.format_exc()
        # 巡检失败：错误信息必须可见（此前 traceback 走 stdout 非事件行被主进程
        # 忽略、error 事件前端无监听 → 「巡检失败却没有任何错误日志」）。
        # 双通道：控制台保留原始堆栈 + log 事件推送前端日志面板。
        try:
            sys.stdout.write(_tb + '\n')
            sys.stdout.flush()
        except Exception:  # noqa: BLE001
            pass
        _err_summary = _t('webui.err_inspection').format(task=cfg['error_task_name'], e=str(e))
        _emit('log', {'msg': _err_summary})
        _emit('log', {'msg': f'[{cfg["error_task_name"]}] 巡检失败堆栈:\n{_tb}'})
        _emit('error', {'msg': f'{_err_summary}\n{_tb}'})
        if task:
            task['status'] = 'error'
            task['error_msg'] = str(e)
        print(f"[巡检] ===== 巡检任务结束（异常）：{_insp_name} ({_insp_host}) db_type={db_type} =====", flush=True)
    finally:
        # #104：无论成功 / 失败 / 中止，都要关闭 getData() 建立的目标库会话、
        # 游标与 SSH 隧道；此前只有子进程退出时才由 OS 关 socket，库端会话
        # 会一直空挂到 wait_timeout（常为 8h），定时巡检按周期累积直到占满。
        try:
            from modules.inspection.engine import close_inspection_session
            close_inspection_session(data)
        except Exception as _ce:
            print(f"[巡检] 释放巡检会话失败: {_ce}", flush=True)
        try:
            _session_scope.__exit__(None, None, None)
        except Exception as _se:
            print(f"[巡检] 释放巡检会话作用域失败: {_se}", flush=True)
# ── 配置基线检查任务 ────────────────────────────────────────
def run_config_task(task_id, db_info, output_format='txt'):
    """配置基线检查 Web UI 任务"""
    emit = socketio.emit
    task = tasks.get(task_id)

    def _emit(event, data):
        msg = data.get('msg', '')
        if msg and task is not None:
            task.setdefault('log', []).append(msg)
        if event == 'log':
            _hub_log(msg, data.get('category', 'inspection'))
        emit(event, data, room=task_id)

    _emit('log', {'msg': f"[{_ts()}] Starting Config Baseline check..."})

    try:
        db_type = db_info.get('db_type', 'mysql')
        reports_dir = str(paths.REPORTS_DIR)
        os.makedirs(reports_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')

        if db_type == 'mysql':
            import pymysql
            conn = pymysql.connect(
                host=db_info['host'], port=int(db_info['port']),
                user=db_info['user'], password=db_info['password'],
                charset='utf8mb4'
            )
            db_label = 'MySQL'
        elif db_type == 'oceanbase':
            import pymysql
            conn = pymysql.connect(
                host=db_info['host'], port=int(db_info.get('port') or 2881),
                user=db_info['user'], password=db_info['password'],
                database=db_info.get('database', 'sys'),
                charset='utf8mb4'
            )
            db_label = 'OceanBase'
        elif db_type in ('pg', 'ivorysql', 'halodb', 'kingbase'):
            import psycopg2
            conn = psycopg2.connect(
                host=db_info['host'], port=int(db_info['port']),
                user=db_info['user'], password=db_info['password'],
                database=db_info.get('database', 'postgres')
            )
            db_label = 'IvorySQL' if db_type == 'ivorysql' else ('HaloDB' if db_type == 'halodb' else 'PostgreSQL')
        else:
            raise ValueError(f"Unsupported db_type: {db_type}")

        _emit('log', {'msg': f"[{_ts()}] Connected to {db_label}, analyzing configuration..."})

        from modules.inspection.config_baseline import get_config_baseline, format_config_baseline_report
        # #104：基线分析抛异常时也必须关闭目标库会话
        try:
            report = get_config_baseline(db_type, conn)
        finally:
            conn.close()

        _emit('log', {'msg': f"[{_ts()}] Generating {output_format.upper()} report..."})

        label = db_info.get('label', db_info.get('host', 'unknown'))
        if output_format == 'pdf':
            from modules.web.pdf_export import generate_config_baseline_pdf_report
            file_name = f"{db_label}配置基线报告_{label}_{timestamp}.pdf"
            ofile = os.path.join(reports_dir, file_name)
            success, result = generate_config_baseline_pdf_report(report, ofile, db_type)
            if not success:
                raise RuntimeError(result)
        else:
            report_text = format_config_baseline_report(report, db_type)
            file_name = f"{db_label}配置基线报告_{label}_{timestamp}.txt"
            ofile = os.path.join(reports_dir, file_name)
            with open(ofile, 'w', encoding='utf-8') as f:
                f.write(report_text)
            # 打印到日志
            for line in report_text.split('\n'):
                if line.strip():
                    _emit('log', {'msg': line})

        _emit('log', {'msg': f"[{_ts()}] Report generated: {file_name}"})

        if task:
            task['status'] = 'done'
            task['report_file'] = ofile
            task['report_name'] = file_name

        _emit('done', {'msg': f"Config Baseline check completed: {file_name}", 'task_id': task_id})
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stdout)
        _emit('error', {'msg': f"Config Baseline check failed: {e}\n{traceback.format_exc()}"})


# ── 索引健康分析任务 ────────────────────────────────────────
def run_index_task(task_id, db_info, output_format='txt'):
    """索引健康分析 Web UI 任务"""
    emit = socketio.emit
    task = tasks.get(task_id)

    def _emit(event, data):
        msg = data.get('msg', '')
        if msg and task is not None:
            task.setdefault('log', []).append(msg)
        if event == 'log':
            _hub_log(msg, data.get('category', 'inspection'))
        emit(event, data, room=task_id)

    _emit('log', {'msg': f"[{_ts()}] Starting Index Health Analysis..."})

    try:
        db_type = db_info.get('db_type', 'mysql')
        reports_dir = str(paths.REPORTS_DIR)
        os.makedirs(reports_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')

        if db_type == 'mysql':
            import pymysql
            conn = pymysql.connect(
                host=db_info['host'], port=int(db_info['port']),
                user=db_info['user'], password=db_info['password'],
                charset='utf8mb4'
            )
            db_label = 'MySQL'
        elif db_type == 'oceanbase':
            import pymysql
            conn = pymysql.connect(
                host=db_info['host'], port=int(db_info.get('port') or 2881),
                user=db_info['user'], password=db_info['password'],
                database=db_info.get('database', 'sys'),
                charset='utf8mb4'
            )
            db_label = 'OceanBase'
        elif db_type in ('pg', 'ivorysql', 'halodb', 'kingbase'):
            import psycopg2
            conn = psycopg2.connect(
                host=db_info['host'], port=int(db_info['port']),
                user=db_info['user'], password=db_info['password'],
                database=db_info.get('database', 'postgres')
            )
            db_label = 'IvorySQL' if db_type == 'ivorysql' else ('HaloDB' if db_type == 'halodb' else 'PostgreSQL')
        else:
            raise ValueError(f"Unsupported db_type: {db_type}")

        _emit('log', {'msg': f"[{_ts()}] Connected to {db_label}, analyzing indexes..."})

        from modules.inspection.index_health import get_index_health, format_index_health_report
        # #104：索引分析抛异常时也必须关闭目标库会话
        try:
            report = get_index_health(db_type, conn)
        finally:
            conn.close()

        _emit('log', {'msg': f"[{_ts()}] Generating {output_format.upper()} report..."})

        label = db_info.get('label', db_info.get('host', 'unknown'))
        if output_format == 'pdf':
            from modules.web.pdf_export import generate_index_health_pdf_report
            file_name = f"{db_label}索引健康分析_{label}_{timestamp}.pdf"
            ofile = os.path.join(reports_dir, file_name)
            success, result = generate_index_health_pdf_report(report, ofile, db_type)
            if not success:
                raise RuntimeError(result)
        else:
            report_text = format_index_health_report(report, db_type)
            file_name = f"{db_label}索引健康分析_{label}_{timestamp}.txt"
            ofile = os.path.join(reports_dir, file_name)
            with open(ofile, 'w', encoding='utf-8') as f:
                f.write(report_text)
            for line in report_text.split('\n'):
                if line.strip():
                    _emit('log', {'msg': line})

        _emit('log', {'msg': f"[{_ts()}] Report generated: {file_name}"})

        if task:
            task['status'] = 'done'
            task['report_file'] = ofile
            task['report_name'] = file_name

        _emit('done', {'msg': f"Index Health Analysis completed: {file_name}", 'task_id': task_id})
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stdout)
        _emit('error', {'msg': f"Index Health Analysis failed: {e}\n{traceback.format_exc()}"})


# ── 连接测试函数 ────────────────────────────────────────────
def _test_mysql_native(kind, host, port, user, password, database=None):
    """MySQL 系原生测试连接（pymysql），与实时监控/大屏口径完全一致。

    此前测试连接优先 JDBC 子进程、15s 实时监控走 pymysql，两者驱动与认证
    行为不同（caching_sha2_password / SSL / host 匹配），会出现「测试连接
    成功但监控认证失败」，进而反复重试累积 MySQL host_cache 触发 1129。
    这里统一为 pymysql，并做一次真实 SELECT VERSION() 验证，不做裸 TCP 探针。
    """
    try:
        import pymysql
    except ImportError:
        return False, '未安装 pymysql（pip install pymysql），无法进行 MySQL 系连接测试'
    _kw = dict(host=host, port=int(port), user=user, password=password,
               connect_timeout=10, read_timeout=10, charset='utf8mb4',
               autocommit=True)
    if database:
        _kw['database'] = database
    _conn = None
    try:
        _conn = pymysql.connect(**_kw)
        with _conn.cursor() as _cur:
            _cur.execute('SELECT VERSION()')
            _ver = _cur.fetchone()[0]
        return True, f'{kind} 连接成功（pymysql）：{_ver}'
    except Exception as e:  # noqa: BLE001 - 连接测试需把驱动原始错误回显给用户
        msg = f'{kind} 连接失败（pymysql）：{e}'
        # 2003 是 TCP 建连阶段超时（尚未到认证/选库），常见于客户端所在机器
        # 与数据库网络不通、防火墙/白名单未放行、或需经 SSH 隧道访问。
        if '(2003,' in str(e) and 'timed out' in str(e).lower():
            msg += ('。TCP 建连超时：请确认运行 RaccoonX 的主机到该 host:port 可达'
                    '（检查防火墙/安全组/白名单，或按需启用 SSH 隧道）')
        return False, msg
    finally:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass


def test_mysql_connection(host, port, user, password, database=None, driver_version=''):
    """测试 MySQL 连接（pymysql，与实时监控/大屏同口径）。"""
    return _test_mysql_native('MySQL', host, port, user, password, database)


def test_mariadb_connection(host, port, user, password, database=None, driver_version=''):
    """测试 MariaDB 连接（pymysql，与实时监控/大屏同口径）。"""
    return _test_mysql_native('MariaDB', host, port, user, password, database)


def test_oceanbase_connection(host, port, user, password, database=None, driver_version=''):
    """测试 OceanBase 连接（pymysql，与实时监控/大屏同口径）。

    user 需含租户拼接（root@tenant），由调用方（_ct_oceanbase）负责拼好后传入；
    OB 握手惰性校验，复用 _oceanbase_native_fallback 的专属诊断文案。
    """
    from modules.jdbc_test_cli import _oceanbase_native_fallback
    return _oceanbase_native_fallback(host, port, user, password, database,
                                      'OceanBase 原生连接失败')


def test_tidb_connection(host, port, user, password, database=None, driver_version=''):
    """测试 TiDB 连接（pymysql，与实时监控/大屏同口径）。"""
    return _test_mysql_native('TiDB', host, port, user, password, database)


def test_starrocks_connection(host, port, user, password, database=None, driver_version=''):
    """测试 StarRocks 连接（FE MySQL 协议端口默认 9030，pymysql 同口径）。

    StarRocks 无 'mysql' 系统库：database 留空时不指定库，避免 1049。
    """
    return _test_mysql_native('StarRocks', host, port, user, password, database)

def test_pg_connection(host, port, user, password, database='postgres', driver_version=''):
    """测试 PostgreSQL 连接（统一 JDBC 子进程隔离；JDBC 不可用回退 psycopg2）。

    JVM 在独立子进程内执行，避免主进程 gevent hub 被钉死；与巡检引擎
    同一套统一连接层（modules.jdbc_connector.open_jdbc_connection）。
    """
    return run_jdbc_test_subprocess('pg', {
        'host': host, 'port': port, 'user': user, 'password': password,
        'database': database,
    }, extra_kwargs={'driver_version': driver_version})

def test_kingbase_connection(host, port, user, password, database='kingbase', driver_version=''):
    """测试 KingbaseES 连接（统一 JDBC 子进程隔离；JDBC 不可用回退 psycopg2）。

    KingbaseES V8 官方驱动 com.kingbase8.jdbc.Driver / jdbc:kingbase8://；
    与巡检引擎同一套统一连接层。
    """
    return run_jdbc_test_subprocess('kingbase', {
        'host': host, 'port': port, 'user': user, 'password': password,
        'database': database,
    }, extra_kwargs={'driver_version': driver_version})


def test_ivorysql_connection(host, port, user, password, database='ivorysql', driver_version=''):
    """测试 IvorySQL 连接（统一 JDBC：兼容 PG 协议，复用 PostgreSQL 驱动）。

    与其它 JDBC 类型一致，在独立子进程内建连（JVM 不进入主进程，
    避免钉死 gevent hub）。驱动 jar 优先驱动管理登记的版本，
    否则回退 drivers/postgresql/ 自动发现。
    """
    return run_jdbc_test_subprocess('ivorysql', {
        'host': host, 'port': port, 'user': user, 'password': password,
        'database': database,
    }, extra_kwargs={'driver_version': driver_version})


def test_halodb_connection(host, port, user, password, database='halo', driver_version=''):
    """测试 HaloDB（羲和）连接（统一 JDBC：兼容 PG 协议，复用 PostgreSQL 驱动）。

    与 IvorySQL 同套路：独立子进程内建连（JVM 不进主进程，避免钉死
    gevent hub）；JDBC 不可用时 jdbc_test_cli 内回退 psycopg2。
    """
    return run_jdbc_test_subprocess('halodb', {
        'host': host, 'port': port, 'user': user, 'password': password,
        'database': database,
    }, extra_kwargs={'driver_version': driver_version})

# (函数已迁移至 modules.oracle_conn_test：def _find_oracle_client_lib_dir)
def test_oracle_connection(host, port, user, password, service_name='ORCL', sysdba=False, jdbc_url=None):
    try:
        import oracledb
        # 解析 "user as sysdba" 语法
        _user = user.strip()
        _mode = oracledb.SYSDBA if (sysdba or re.search(r'\bas\s+sysdba\b', _user, re.IGNORECASE)) else None
        _user = re.sub(r'\s+as\s+sysdba\b', '', _user, flags=re.IGNORECASE).strip()
        _jdbc = (jdbc_url or '').strip()
        if _jdbc and _jdbc.lstrip().upper().startswith('(DESCRIPTION'):
            # 纯 TNS 描述符：oracledb 可直接作为 dsn 使用
            kw = dict(user=_user, password=password, dsn=_jdbc)
        else:
            kw = dict(user=_user, password=password, host=host, port=int(port),
                      service_name=service_name, tcp_connect_timeout=15)
        if _mode is not None:
            kw['mode'] = _mode
        try:
            try:
                conn = oracledb.connect(**kw)
            except TypeError as te:
                if 'tcp_connect_timeout' in str(te):
                    kw.pop('tcp_connect_timeout', None)
                    conn = oracledb.connect(**kw)
                else:
                    raise
        except Exception as e:
            err_str = str(e)
            if 'DPY-3010' in err_str or 'DPY-3015' in err_str:
                # thin mode 不支持 11g / 老密码验证器(0x939)，尝试 thick mode
                _ok = False
                try:
                    oracledb.init_oracle_client()
                    _ok = True
                except Exception:
                    pass
                if not _ok:
                    # 使用辅助函数查找 Oracle Client 目录（支持 lib/ 子目录）
                    _lib_dir = _find_oracle_client_lib_dir()
                    if _lib_dir:
                        try:
                            oracledb.init_oracle_client(lib_dir=_lib_dir)
                            _ok = True
                        except Exception:
                            pass
                if not _ok:
                    return False, 'Oracle 11g 需要 Instant Client，请将包解压到 drivers/oracle_client/ 对应平台目录（支持根目录或 lib/ 子目录）'
                conn = oracledb.connect(**kw)
            else:
                raise
        cur = conn.cursor()
        cur.execute("SELECT BANNER FROM V$VERSION WHERE ROWNUM=1")
        ver = cur.fetchone()[0]
        cur.close()
        conn.close()
        return True, ver
    except Exception as e:
        return False, str(e)

def test_dm_connection(host, port, user, password, driver_version=''):
    # 优先使用 JDBC 驱动（纯 Java，无需达梦原生客户端 libdmcrypt），
    # 驱动 jar 优先「数据库驱动管理」中登记的指定版本，否则
    # 置于 <项目根>/drivers/dm8/DmJdbcDriver*.jar。无原生客户端依赖，
    # 从根本上规避 -70089 Encryption module failed to load。
    try:
        from modules.jdbc_test_cli import _find_dm_jdbc_jar
        _jar = _find_dm_jdbc_jar()
    except Exception:  # noqa: BLE001 - 导入失败则按无 JDBC 处理，走 dmPython 回退
        _jar = None
    if _jar:
        return run_jdbc_test_subprocess('dm', {
            'host': host, 'port': port, 'user': user, 'password': password,
        }, extra_kwargs={'driver_version': driver_version})

    # 回退：dmPython（需要本机安装达梦客户端原生库 libdmcrypt.so）
    try:
        import dmPython
        conn = dmPython.connect(user=user, password=password, server=host, port=int(port))
        cur = conn.cursor()
        cur.execute("SELECT STATUS$ FROM V$INSTANCE")
        ver = cur.fetchone()[0]
        cur.close()
        conn.close()
        return True, ver
    except Exception as e:
        err = str(e)
        if 'No module named' in err and 'dmPython' in err:
            return False, ('未安装 dmPython 驱动，且 drivers/dm8/ 下未找到 JDBC 驱动'
                           '（DmJdbcDriver*.jar），无法测试达梦连接。请将达梦 JDBC 驱动'
                           '放入 drivers/dm8/（推荐，免装客户端）。')
        if '-70089' in err or 'Encryption module' in err or 'dmCrypt' in err:
            return False, ('达梦客户端原生库(dmCrypt)未加载，无法用 dmPython 连接。推荐将达梦 JDBC '
                           '驱动 DmJdbcDriver*.jar 放入 drivers/dm8/（免装客户端即可测试）；'
                           '或在运行本服务的机器安装 DM8 客户端（与数据库同大版本），并将其 bin 目录加入 '
                           'LD_LIBRARY_PATH(Linux)/PATH(Windows)后重启服务。'
                           f'（原始错误：{err}）')
        return False, err


def test_yashandb_connection(host, port, user, password, database='yashandb', driver_version=''):
    """测试 YashanDB 连接（统一 JDBC 子进程隔离；JDBC 不可用回退 yasdb）。

    YashanDB 官方驱动 com.yashandb.jdbc.Driver / jdbc:yashandb://；
    与巡检引擎同一套统一连接层。
    """
    return run_jdbc_test_subprocess('yashandb', {
        'host': host, 'port': port, 'user': user, 'password': password,
        'database': database,
    }, extra_kwargs={'driver_version': driver_version})


def test_gbase_connection(host, port, user, password, database='testdb', gbase_server_name='gbase01', driver_version=''):
    """测试 GBase 8s 连接（JDBC 模式，使用 jaydebeapi）"""
    try:
        from modules.entrypoints.main_gbase import test_gbase_jdbc_connection
        return test_gbase_jdbc_connection(host, port, user, password, database, gbase_server_name, driver_version)
    except Exception as e:
        return False, f"导入 main_gbase 失败：{e}"

def _get_sqlserver_driver():
    """获取系统已安装的 SQL Server ODBC 驱动（按优先级排序）"""
    try:
        import pyodbc
        installed = [d for d in pyodbc.drivers() if d.strip()]
        preferred = ['ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server',
                     'ODBC Driver 13 for SQL Server', 'SQL Server']
        for d in preferred:
            if d in installed:
                return d
        if installed:
            return installed[0]
    except Exception:
        pass
    return 'ODBC Driver 17 for SQL Server'


def _build_sqlserver_conn_str(host, port, user, password, database=None, timeout=10):
    """
    构建 SQL Server ODBC 连接字符串（动态检测驱动）
    密码为 None/空串时省略 PWD（Windows 认证）；
    密码中含分号时用单引号包裹，避免断串。
    """
    driver = _get_sqlserver_driver()
    # 详细调试
    print(f"[SQL Server] password 类型: {type(password)}, 值长度: {len(str(password)) if password else 0}, repr: {repr(password)}")
    # 拼 UID（用户名）
    uid_part = ";UID=" + str(user) if user else ""
    # 拼 PWD（密码为 None 或空字符串时完全省略，触发 Windows 认证）
    pwd_part = ""
    if password and str(password):
        _pwd = str(password)
        if ';' in _pwd:
            pwd_part = ";PWD='" + _pwd + "'"
        else:
            pwd_part = ";PWD=" + _pwd
    conn_str = ("DRIVER={" + driver + "};"
                "SERVER=" + str(host) + "," + str(port) +
                uid_part + pwd_part +
                ";TrustServerCertificate=yes;Connection Timeout=" + str(timeout))
    if database:
        conn_str += ";DATABASE=" + str(database)
    # 调试输出（密码打码）
    _debug_pwd = "***" if password else "(empty/None)"
    print(f"[SQL Server] 连接字符串调试: DRIVER={{{driver}}};SERVER={host},{port};UID={user};PWD={_debug_pwd};DB={database}")
    return conn_str


def test_sqlserver_connection(host, port, user, password, database='master'):
    """测试 SQL Server 连接（调用 main_sqlserver 的 connect 方法，支持多驱动 fallback）"""
    try:
        from modules.entrypoints.main_sqlserver import SQLServerInspector
        inspector = SQLServerInspector(host, int(port), user, password, database)
        try:
            ok, ver = inspector.connect()
            if ok:
                return True, ver
            else:
                return False, ver
        finally:
            # #104：连通性探测也必须立即释放目标库会话
            inspector.disconnect()
    except Exception as e:
        return False, str(e)


def test_sqlserver_jdbc_connection(host, port, user, password, database='master',
                                   jdbc_opts=None, **kwargs):
    """测试 SQL Server JDBC 连接（双轨：odbc / jdbc / auto）。

    Args:
        host / port / user / password / database: 标准连接参数
        jdbc_opts: 可选 dict，JDBC 选项包。task_configs['sqlserver_jdbc'] 的
            connect_test_args 以**第 6 个位置参数**传入该 dict（**kwargs 只能吸收
            关键字参数，无法吸收位置参数，故需显式形参）。
        connection_mode: 'odbc' | 'jdbc' | 'auto'（缺省/空串 → 'jdbc'）
            - 'jdbc'：强制 JDBC。环境不可用时**直接返回错误，绝不回退 ODBC**。
            - 'auto'：JDBC 优先，环境不可用或连接失败时回退 ODBC。
            - 'odbc'：直接走 pyodbc。
        jdbc_url / instance_name / encrypt / trust_server_certificate: JDBC 专用

    Returns:
        (ok, msg)：ok=True 时 msg 是版本可读串（如 'Microsoft SQL Server 2019'）
    """
    # 合并两种传参风格：关键字参数（老调用/测试）与位置 dict（task_configs 调用）。
    # jdbc_opts 优先级更高，因为它是任务配置显式构造的完整选项包。
    opts = {**kwargs, **(jdbc_opts or {})}
    # 本函数只服务 sqlserver_jdbc 类型：缺省 / 空串一律按 'jdbc' 处理（向后兼容旧实例）。
    # 需要 ODBC 的场景由 'sqlserver' 类型或显式 connection_mode='odbc' 覆盖。
    connection_mode = (opts.get('connection_mode') or 'jdbc').strip().lower()
    try:
        # 走双轨入口（main_sqlserver_dual 自动按 mode 路由 JDBC/ODBC）
        from modules.entrypoints.main_sqlserver_dual import jdbc_unavailable_reason

        # 显式 'jdbc'：环境不满足必须直接报错，**绝不静默回退 ODBC**，
        # 否则用户会看到与所选模式无关的 unixODBC 'SQL Server' 报错（误导性极强）。
        if connection_mode == 'jdbc':
            _reason = jdbc_unavailable_reason()
            if _reason:
                return False, f'JDBC 驱动/JVM 环境不可用: {_reason}'

        # 'auto' 时探测，不可用则回退 ODBC；'jdbc' 走到此处说明环境已就绪
        if connection_mode == 'jdbc' or (
                connection_mode == 'auto' and jdbc_unavailable_reason() is None):
            # 用 dual getData 触发 connect + 立即断开
            from modules.entrypoints.main_sqlserver_dual import SQLServerDualInspector
            try:
                insp = SQLServerDualInspector(
                    host=host, port=int(port), user=user, password=password,
                    database=database, connection_mode=connection_mode,
                    ssh_info={
                        'database': database,
                        'jdbc_url': opts.get('jdbc_url', '') or '',
                        'instance_name': opts.get('instance_name', '') or '',
                        'encrypt': bool(opts.get('encrypt', False)),
                        'trust_server_certificate': bool(opts.get('trust_server_certificate', True)),
                    },
                )
                ok, msg = insp.connect()
                try:
                    insp.disconnect()
                except Exception:
                    pass
                return ok, msg
            except Exception as e:
                if connection_mode == 'jdbc':
                    return False, f'JDBC 连接失败: {e}'
                # auto 模式：回退 ODBC
        # odbc 模式 或 auto 回退
        return test_sqlserver_connection(host, port, user, password, database)
    except Exception as e:
        return False, f'test_sqlserver_jdbc_connection 异常: {e}'


def test_plugin_connection(db_type, host, port, user, password, **kwargs):
    """
    测试插件数据库类型的连接
    
    参数:
        db_type: 数据库类型（插件定义的db_type）
        host: 主机地址
        port: 端口
        user: 用户名
        password: 密码
        **kwargs: 其他参数（如service_name, sysdba等）
    
    返回:
        (ok, msg) - ok为True表示连接成功
    """
    try:
        from modules.pluginkit.loader import discover_plugins
        plugins = discover_plugins()
        
        # 查找匹配的插件
        plugin_info = None
        for p in plugins:
            if p.get('enabled') and p.get('db_type') == db_type:
                plugin_info = p
                break
        
        if not plugin_info:
            return False, f'插件 {db_type} 未启用或不存在'
        
        # 动态导入插件模块
        import importlib.util
        plugin_dir = plugin_info.get('path')
        if not plugin_dir or not os.path.exists(plugin_dir):
            return False, f'插件目录不存在: {plugin_dir}'
        
        # 插件主文件应该是 main_plugin.py
        plugin_path = os.path.join(plugin_dir, 'main_plugin.py')
        if not os.path.exists(plugin_path):
            return False, f'插件主文件不存在: {plugin_path}'
        
        # 导入插件模块
        spec = importlib.util.spec_from_file_location("plugin_module", plugin_path)
        if spec is None:
            return False, f'无法加载插件模块: {plugin_path}'
        
        plugin_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin_module)
        
        # 从插件信息中获取主类名（优先使用 plugin.json 中的 main_class 字段）
        main_class_name = plugin_info.get('main_class')
        
        # 检查插件是否提供测试连接函数
        if hasattr(plugin_module, 'test_connection'):
            # 调用插件的测试连接函数
            return plugin_module.test_connection(host, port, user, password, **kwargs)
        else:
            # 插件没有提供测试连接函数，尝试创建插件类的实例并连接
            # 优先使用 plugin.json 中的 main_class 字段
            plugin_class = None
            if main_class_name:
                if hasattr(plugin_module, main_class_name):
                    plugin_class = getattr(plugin_module, main_class_name)
            
            # 如果 plugin.json 中没有 main_class 字段，则使用查找逻辑
            if plugin_class is None:
                for attr_name in dir(plugin_module):
                    attr = getattr(plugin_module, attr_name)
                    if isinstance(attr, type) and hasattr(attr, '__init__'):
                        # 检查是否是插件主类，排除基类
                        if attr_name == 'BaseInspectionEngine':
                            continue
                        if 'Inspector' in attr_name or 'Plugin' in attr_name or 'Inspection' in attr_name:
                            plugin_class = attr
                            break
            
            if plugin_class is None:
                return False, f'插件 {db_type} 没有提供测试连接函数，也没有找到插件主类'
            
            # 创建插件实例并测试连接
            # 这里假设插件类的构造函数接受(host, port, user, password, database)参数
            service_name = kwargs.get('service_name', '')
            try:
                instance = plugin_class(host, port, user, password, service_name)
                if hasattr(instance, 'connect'):
                    try:
                        ok, msg = instance.connect()
                        return ok, msg
                    finally:
                        # #104：插件连通性探测结束即关闭会话
                        from modules.inspection.engine import close_inspection_session
                        close_inspection_session(instance)
                else:
                    return False, f'插件 {db_type} 的主类没有 connect 方法'
            except Exception as e:
                return False, f'插件 {db_type} 连接测试失败: {e}'
    
    except ImportError as e:
        return False, f'插件加载失败: {e}'
    except Exception as e:
        return False, f'插件连接测试失败: {e}'


# ═══════════════════════════════════════════════════════════════════════════
#  连接测试注册表（真插件化基础设施）
#  把 /api/test_db 与 /api/pro/datasources/test-connection 两处 elif 链统一为
#  "注册表 + 插件 connect_test 字段" 查表。新增复用已有协议的插件只需在
#  plugin.json 写 connect_test: "mysql"/"pg"/...，无需在此改 elif。
# ═══════════════════════════════════════════════════════════════════════════
from modules.driver_registry import JDBC_PLUGIN_TO_CATALOG
from modules.db_types.dbtype_registry import (
    CONNECTION_TESTERS,
    get_db_meta,
    resolve_connection_tester,
    load_all_db_types,
    register_connection_tester,
)


def _conn_ok(flavor):
    """按路由风格返回成功响应（regular 用 msg，pro 用 message）。"""
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'}
    return {'ok': True, 'msg': '连接成功'}


def _parse_plugin_conn_result(db_type, ok, msg):
    """调用插件实例的 parse_connection_result()（无侵入式架构），返回附加字段。"""
    extra = {}
    try:
        from modules.pluginkit.loader import get_plugin_instance
        plugin = get_plugin_instance(db_type)
        if plugin and hasattr(plugin, 'parse_connection_result'):
            r = plugin.parse_connection_result(ok, msg)
            if r and isinstance(r, dict):
                extra.update(r)
    except Exception as e:
        app.logger.warning(f"调用插件 {db_type} 的 parse_connection_result() 失败: {e}")
    return extra


# —— 各 db_type 连接测试处理器（flavor 感知：'regular' / 'pro'） —— #
def _ct_mysql(data, flavor):
    """MySQL 连接测试：regular/pro 统一走 pymysql，与实时监控/大屏同驱动口径。"""
    ok, msg = test_mysql_connection(data['host'], data['port'], data['user'],
                                    data['password'], data.get('database'))
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'} if ok else {'ok': False, 'error': msg}
    return {'ok': ok, 'msg': msg}


def _ct_starrocks(data, flavor):
    """StarRocks 连接测试：regular/pro 统一走 pymysql，与实时监控同口径。"""
    ok, msg = test_starrocks_connection(data['host'], data['port'], data['user'],
                                        data['password'], data.get('database'))
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'} if ok else {'ok': False, 'error': msg}
    return {'ok': ok, 'msg': msg}


def _ct_mariadb(data, flavor):
    """MariaDB 连接测试：regular/pro 统一走 pymysql，与实时监控/大屏同驱动口径。

    历史 bug：曾复用 _ct_mysql → 测试连接被路由到 MySQL 链路（jdbc:mysql:// +
    mysql catalog），登记了 MariaDB 专用驱动的用户会误报「mysql 驱动未找到」。
    """
    ok, msg = test_mariadb_connection(data['host'], data['port'], data['user'],
                                      data['password'], data.get('database'))
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'} if ok else {'ok': False, 'error': msg}
    return {'ok': ok, 'msg': msg}


def _ct_oceanbase(data, flavor):
    """OceanBase 连接测试：regular/pro 统一走 pymysql，与实时监控/大屏同口径。

    复用 OceanBase 专属诊断：捕获 (2013, 'Lost connection ...') 等并给出针对 OB 的
    提示（租户格式 / host 白名单 / 建议装官方 JDBC 驱动），而非裸 pymysql 错误元组。
    """
    _ob_user = data['user'] + '@' + data['tenant'] if data.get('tenant') else data['user']
    ok, msg = test_oceanbase_connection(data['host'], data['port'], _ob_user,
                                        data['password'], data.get('database'))
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'} if ok else {'ok': False, 'error': msg}
    return {'ok': ok, 'msg': msg}


def _ct_pg(data, flavor, db_default='postgres'):
    # 注意：data.get('database') 可能是空串/None（前端未填），必须 or db_default 兜底，
    # 否则子进程测试函数里 '' or 'postgres' 会退到 PG 默认库，误报 database not exist。
    _db = data.get('database') or db_default
    if flavor == 'regular':
        ok, msg = test_pg_connection(data['host'], data['port'], data['user'],
                                     data['password'], _db, data.get('driver_version', '') or '')
        return {'ok': ok, 'msg': msg}
    import psycopg2
    psycopg2.connect(host=data['host'], port=data['port'], user=data['user'],
                     password=data['password'], dbname=_db, connect_timeout=10).close()
    return _conn_ok('pro')


def _ct_ivorysql(data, flavor):
    """IvorySQL 连接测试：regular 走 IvorySQL JDBC 子进程（jdbc:postgresql:// + PG 驱动，
    类型 'ivorysql' 保证 catalog 与默认库名正确）；pro 走 psycopg2 直连。"""
    _db = data.get('database') or 'ivorysql'
    if flavor == 'regular':
        ok, msg = test_ivorysql_connection(data['host'], data['port'], data['user'],
                                           data['password'], _db, data.get('driver_version', '') or '')
        return {'ok': ok, 'msg': msg}
    import psycopg2
    psycopg2.connect(host=data['host'], port=data['port'], user=data['user'],
                     password=data['password'], dbname=_db, connect_timeout=10).close()
    return _conn_ok('pro')


def _ct_halodb(data, flavor):
    """HaloDB（羲和）连接测试：regular 走 JDBC 子进程（复用 PG 驱动）；pro 走 psycopg2 直连。"""
    _db = data.get('database') or 'halo'
    if flavor == 'regular':
        ok, msg = test_halodb_connection(data['host'], data['port'], data['user'],
                                         data['password'], _db, data.get('driver_version', '') or '')
        return {'ok': ok, 'msg': msg}
    import psycopg2
    psycopg2.connect(host=data['host'], port=data['port'], user=data['user'],
                     password=data['password'], dbname=_db, connect_timeout=10).close()
    return _conn_ok('pro')


def _ct_kingbase(data, flavor):
    """KingbaseES 连接测试：regular 走 KingbaseES JDBC 子进程（jdbc:kingbase8:// +
    com.kingbase8.jdbc.Driver，类型 'kingbase'）；pro 走 psycopg2 直连。

    历史 bug：曾复用 _ct_pg → regular 分支硬编码 test_pg_connection，把 Kingbase
    测试连接路由到 PostgreSQL 链路（PG 驱动 + 默认库 postgres），Kingbase 服务器
    无 postgres 库即报 FATAL: database "postgres" does not exist。
    """
    _db = data.get('database') or 'kingbase'
    if flavor == 'regular':
        ok, msg = test_kingbase_connection(data['host'], data['port'], data['user'],
                                           data['password'], _db, data.get('driver_version', '') or '')
        return {'ok': ok, 'msg': msg}
    import psycopg2
    psycopg2.connect(host=data['host'], port=data['port'], user=data['user'],
                     password=data['password'], dbname=_db, connect_timeout=10).close()
    return _conn_ok('pro')


# (函数已迁移至 modules.oracle_conn_test：def _normalize_oracle_dsn)
# (函数已迁移至 modules.oracle_conn_test：def _ct_oracle_pro)
def _ct_oracle(data, flavor):
    """Oracle 连接测试 —— 走子进程隔离。

    oracledb thin 模式与 gevent monkey-patch 不兼容（连接会挂死），且启用 Instant
    Client 时的 thick/OCI 原生库同样会在被 patch 的主进程里钉死 hub。无论 regular
    还是 pro、是否配置 SSH，统一在干净子进程内执行：子进程复用 ``_ct_oracle_pro``
    处理 SSH 隧道与 thick 回退，杜绝在主进程冻结整个界面（同 hgdb/db2 的修复思路）。
    """
    _kwargs = dict(
        service_name=data.get('service_name', '') or '',
        sysdba=bool(data.get('sysdba', False)),
        jdbc_url=data.get('jdbc_url') or None,
        ssh_host=data.get('ssh_host', '') or '',
        ssh_port=int(data.get('ssh_port', 22) or 22),
        ssh_user=data.get('ssh_user', '') or 'root',
        ssh_password=data.get('ssh_password', '') or '',
    )
    ok, msg = run_jdbc_test_subprocess('oracle', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'Oracle')


def _ct_dm(data, flavor):
    _dv = data.get('driver_version', '') or ''
    if flavor == 'regular':
        ok, msg = test_dm_connection(data['host'], data['port'], data['user'],
                                     data['password'], _dv)
        return {'ok': ok, 'msg': msg}
    # pro flavor：优先 JDBC（免达梦原生客户端），回退 dmPython
    try:
        from modules.jdbc_test_cli import _find_dm_jdbc_jar
        _jar = _find_dm_jdbc_jar()
    except Exception:  # noqa: BLE001
        _jar = None
    if _jar:
        ok, msg = run_jdbc_test_subprocess('dm', data)
        # 前端数据源测试读取 data.msg；必须用 msg 携带 JDBC 驱动信息，
        # 不能用 _conn_ok('pro')（其返回 message='连接成功'，会被前端丢弃）。
        if ok:
            return {'ok': True, 'msg': msg}
        return {'ok': False, 'error': msg}
    import dmPython
    try:
        conn = dmPython.connect(server=data['host'], port=int(data['port']),
                                 user=data['user'], password=data['password'])
        conn.close()
    except Exception as de:
        if 'exception set' in str(de):
            return {'ok': False, 'error': f'达梦连接失败，请检查用户名（默认SYSDBA）、密码和端口（{data["host"]}:{data["port"]}）'}
        raise
    return _conn_ok('pro')


def _ct_sqlserver(data, flavor):
    if flavor == 'regular':
        ok, msg = test_sqlserver_connection(data['host'], data['port'], data['user'],
                                            data['password'], data.get('database', 'master'))
        return {'ok': ok, 'msg': msg}
    import pyodbc
    conn_str = _build_sqlserver_conn_str(data['host'], data['port'], data['user'],
                                         data['password'], timeout=10)
    pyodbc.connect(conn_str).close()
    return _conn_ok('pro')


def _ct_sqlserver_jdbc(data, flavor):
    """SQL Server (JDBC) 连接测试：按 connection_mode 透传到双轨测试方法。

    缺省 / 空串 → 'jdbc'（本类型语义即 JDBC；旧实例无该字段时向后兼容）。
    """
    _mode = (data.get('connection_mode') or 'jdbc').strip().lower()
    _host = data['host']
    _port = int(data['port'])
    _db = data.get('database', 'master') or 'master'

    def _odbc():
        """ODBC 路径不涉及 JVM，可留在主进程（pyodbc 自带 timeout=10）。"""
        return test_sqlserver_jdbc_connection(
            _host, _port, data['user'], data['password'], _db,
            {'connection_mode': 'odbc'})

    if _mode == 'odbc':
        ok, msg = _odbc()
        return _jdbc_conn_result(ok, msg, flavor, 'SQL Server (JDBC)')

    # jdbc / auto：JDBC 部分必须隔离到子进程，否则 JVM 会冻结整个 gevent 服务
    _kwargs = dict(database=_db,
                   jdbc_url=data.get('jdbc_url') or None,
                   instance_name=data.get('instance_name') or '',
                   encrypt=bool(data.get('encrypt', False)),
                   trust_server_certificate=bool(data.get('trust_server_certificate', True)),
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('sqlserver_jdbc', data, _kwargs)
    if not ok and _mode == 'auto':
        ok2, msg2 = _odbc()
        if ok2:
            return _jdbc_conn_result(True, msg2, flavor, 'SQL Server (JDBC)')
    return _jdbc_conn_result(ok, msg, flavor, 'SQL Server (JDBC)')


def _ct_tidb(data, flavor):
    """TiDB 连接测试：regular/pro 统一走 pymysql，与实时监控/大屏同驱动口径。"""
    ok, msg = test_tidb_connection(data['host'], data['port'], data['user'],
                                   data['password'], data.get('database'))
    if flavor == 'pro':
        return {'ok': True, 'message': '连接成功'} if ok else {'ok': False, 'error': msg}
    return {'ok': ok, 'msg': msg}


def _ct_yashandb(data, flavor):
    if flavor == 'regular':
        ok, msg = test_yashandb_connection(data['host'], data['port'], data['user'],
                                           data['password'], data.get('database') or 'yashandb',
                                           data.get('driver_version', '') or '')
        return {'ok': ok, 'msg': msg}
    try:
        import yasdb
        yasdb.connect(host=data['host'], port=int(data['port']), user=data['user'],
                      password=data['password']).close()
    except ImportError as e:
        return {'ok': False, 'error': f'yasdb 驱动未安装: {str(e)}'}
    return _conn_ok('pro')


def _ct_gbase(data, flavor):
    _dv = data.get('driver_version', '') or ''
    _gserver = data.get('gbase_server_name', 'gbase01') or 'gbase01'
    _db = data.get('database', 'testdb') or 'testdb'
    if flavor == 'regular':
        ok, msg = test_gbase_connection(data['host'], data['port'], data['user'], data['password'],
                                        _db, _gserver, _dv)
        return {'ok': ok, 'msg': msg}
    # pro flavor：与 dm/sqlserver_jdbc 一样，把 JVM 隔离到子进程，避免钉死 gevent hub。
    # 同时把 driver_version / database / server 透传给 jdbc_test_cli._test_gbase_jdbc。
    _ok, _msg = run_jdbc_test_subprocess('gbase', {
        'host': data['host'], 'port': data['port'],
        'user': data['user'], 'password': data['password'],
    }, extra_kwargs={
        'database': _db,
        'gbase_server_name': _gserver,
        'driver_version': _dv,
    })
    if not _ok:
        return {'ok': False, 'error': _msg}
    return {'ok': True, 'msg': _msg}


def _ct_redis(data, flavor):
    if flavor == 'regular':
        ok, msg = test_plugin_connection(data['db_type'], data['host'], data['port'], data['user'],
                                         data['password'], database=data.get('database', ''),
                                         seed_nodes=data.get('seed_nodes', ''))
        if ok is not None:
            return {'ok': ok, 'msg': msg}
        return {'ok': False, 'msg': _t('webui.err_unknown_db_type')}
    ok, msg = test_plugin_connection(data['db_type'], data['host'], data['port'], data['user'],
                                     data['password'], database=data.get('database', ''),
                                     seed_nodes=data.get('seed_nodes', ''))
    if ok:
        return {'ok': True, 'message': msg}
    return {'ok': False, 'error': msg} if msg else \
        {'ok': False, 'error': f"不支持的数据库类型: {data['db_type']}"}


def _ct_mongodb(data, flavor):
    _kwargs = dict(
        database=data.get('database', 'admin'),
        connect_mode=data.get('connect_mode', 'standard'),
        auth_source=data.get('auth_source', 'admin'),
        auth_mechanism=data.get('auth_mechanism', ''),
        replica_set=data.get('replica_set', ''),
        tls=bool(data.get('tls', False)),
        tls_ca_file=data.get('tls_ca_file', ''),
        tls_cert_key_file=data.get('tls_cert_key_file', ''),
        tls_allow_invalid_certs=bool(data.get('tls_allow_invalid_certs', False)),
    )
    if flavor == 'regular':
        ok, msg = test_plugin_connection(data['db_type'], data['host'], data['port'], data['user'],
                                         data['password'], **_kwargs)
        if ok is not None:
            result = {'ok': ok, 'msg': msg}
            result.update(_parse_plugin_conn_result(data['db_type'], ok, msg))
            return result
        return {'ok': False, 'msg': _t('webui.err_unknown_db_type')}
    ok, msg = test_plugin_connection(data['db_type'], data['host'], data['port'], data['user'],
                                     data['password'], **_kwargs)
    if ok:
        return {'ok': True, 'message': msg}
    return {'ok': False, 'error': msg} if msg else \
        {'ok': False, 'error': f"不支持的数据库类型: {data['db_type']}"}


# ══════════════════════════════════════════════════════════════════
# JDBC 连接测试：子进程隔离
# ══════════════════════════════════════════════════════════════════
# 【问题】点「测试连接」后整个 Web 界面卡死（HGDB / DB2 / SQL Server(JDBC)）。
# 【根因】两层叠加：
#   1) Web 服务默认跑在 gevent 协作式服务器上（_socketio_async_mode='gevent'，
#      见本文件 _resolve_async_mode）。gevent 是单线程协程模型，且本进程**没有**
#      执行 monkey.patch_all()，因此任何不主动让出执行权的调用都会把整个 hub
#      钉死——不只是当前请求转圈，而是所有 HTTP/WebSocket 请求全部停摆，
#      用户观感就是「整个界面卡死」。
#   2) 这三类数据源都通过 JPype 在**当前进程内**启动 JVM 再调
#      DriverManager.getConnection。JVM 启动本身要数秒，且跑在原生 OS 线程上，
#      连接阶段完全在 C/Java 层阻塞，Python 层既无法让出也无法中断。
#      IvorySQL 之所以不卡，是因为它走原生 psycopg2 且带 connect_timeout=10，
#      正常几十毫秒就返回，用户感知不到。
# 【解法】把 JVM 彻底赶出主进程：
#   - 主进程只负责 spawn 子进程（同一个 exe 加 --jdbc-test-cli）+ 协作式轮询等待；
#   - 等待期间用 gevent.sleep 让出执行权 → 界面全程可用；
#   - 超时直接杀子进程树，JVM 随之消失，主进程不受任何残留影响。
# MySQL 系（mysql/mariadb/tidb/oceanbase）已统一为 pymysql 测试连接，与实时监控/
# 大屏同口径，不再列入 JDBC 子进程类型（避免给它们分配 60s 的 JVM 超时）。
JDBC_SUBPROCESS_DB_TYPES = ('hgdb', 'db2', 'sqlserver_jdbc', 'oracle_jdbc', 'oracle', 'ivorysql', 'pg', 'kingbase', 'yashandb')
JDBC_TEST_TIMEOUT = 50  # 秒；需覆盖 JVM 冷启动(3~10s) + JDBC 登录超时(10~15s)；
# Oracle 走 thin(16s 上限) → thick(12s 上限) 两段尝试（见 oracle_conn_test._THIN_TOTAL_S），
# 加上杀软对新版未签名 exe 每次子进程 spawn 的实时扫描，30s 在部分用户环境不够。

# 需要整条巡检任务隔离到子进程的数据库类型（均依赖进程内 JVM/JPype）。
# 与 driver_registry.JDBC_PLUGIN_TO_CATALOG 对齐：JDBC 插件 + 核心内置 dm/gbase/ivorysql，
# 任何新增 JDBC 类型必须同步加入，否则主进程内启 JVM 会钉死 gevent hub。
JVM_INSPECTION_DB_TYPES = ('hgdb', 'db2', 'sqlserver_jdbc', 'oracle_jdbc', 'dm', 'gbase', 'clickhouse', 'uxdb', 'ivorysql', 'halodb', 'pg', 'kingbase', 'yashandb', 'vastbase')
JDBC_INSPECTION_TIMEOUT = 3600  # 巡检任务整体硬超时（秒）


def _cooperative_sleep(seconds):
    """让出执行权且不冻结 gevent hub。

    gevent 模式下用 gevent.sleep（会切回 hub 处理其它请求）；其余模式退化为
    time.sleep。注意本进程未 monkey-patch，time.sleep 会真实阻塞 hub，
    因此这个分支判断不能省。
    """
    if _socketio_async_mode == 'gevent':
        try:
            import gevent as _gv
            _gv.sleep(seconds)
            return
        except Exception:
            pass
    time.sleep(seconds)


def _kill_process_tree(proc):
    """强杀子进程及其派生进程（JVM 可能另起子进程）。"""
    import subprocess as _sp
    try:
        if os.name == 'nt':
            _flags = getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
            _sp.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                    stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                    creationflags=_flags, timeout=10)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


# ── 子进程异常退出诊断 ────────────────────────────────────────────────
# Windows 上 Popen.returncode 是无符号 NTSTATUS，POSIX 上为 -signal。子进程
# 若在这些状态下结束，来不及写出结果行，前端只能看到一句「未返回结果」。
# 把常见崩溃码翻译成「可能原因 + 处理建议」，让用户知道下一步该做什么。
_SUBPROC_NTSTATUS_DIAG = {
    0xC0000005: ('内存访问冲突 (STATUS_ACCESS_VIOLATION)', '原生驱动或 JVM 崩溃'),
    0xC0000006: ('内存映射文件读取失败 (STATUS_IN_PAGE_ERROR)', '驱动文件所在磁盘/网络盘读取失败，或文件被占用、损坏'),
    0xC000001D: ('非法指令 (STATUS_ILLEGAL_INSTRUCTION)', '驱动/JVM 与 CPU 指令集不兼容'),
    0xC0000135: ('缺少动态库 (STATUS_DLL_NOT_FOUND)', 'JDK / Instant Client / 数据库客户端 DLL 缺失或 PATH 未配置'),
    0xC0000142: ('动态库初始化失败 (STATUS_DLL_INIT_FAILED)', '客户端 DLL 与系统或驱动版本冲突'),
    0xC00000FD: ('栈溢出 (STATUS_STACK_OVERFLOW)', '原生驱动递归过深或线程栈不足'),
    0xC0000409: ('栈缓冲区损坏 (STATUS_STACK_BUFFER_OVERRUN)', '原生驱动/JVM 检测到内存越界并主动终止'),
    0xC000013A: ('用户中断 (STATUS_CONTROL_C_EXIT)', '子进程收到 Ctrl+C 或控制台关闭信号'),
}
_SUBPROC_SIGNAL_DIAG = {
    11: ('段错误 (SIGSEGV)', '原生驱动或 JVM 崩溃'),
    6: ('中止 (SIGABRT)', '原生驱动检测到严重错误并主动终止'),
    9: ('被强制终止 (SIGKILL)', '系统 OOM 或外部进程强杀'),
    15: ('被终止 (SIGTERM)', '收到外部终止信号'),
    7: ('总线错误 (SIGBUS)', '驱动文件/内存映射访问异常'),
    4: ('非法指令 (SIGILL)', '驱动与 CPU 指令集不兼容'),
}
_ORACLE_CRASH_ADVICE = (
    '① 若当前是「Oracle (JDBC)」，改用「Oracle」类型（thin 模式无需 JVM 与 Instant Client）；'
    '反之若连 11g 等老版本，改用「Oracle (JDBC)」并在「数据库驱动管理」上传 ojdbc6/ojdbc8。'
    '② 先取消「以 SYSDBA 身份验证连接」和「使用 SID 连接」，改用 service_name 与普通账号复测。'
    '③ 确认 JDK 与 Oracle Instant Client 位数一致（同为 64 位）、版本匹配，必要时重装。'
    '④ 重启平台后重试，排除上次崩溃残留的 JVM/OCI 状态。'
)
_GENERIC_CRASH_ADVICE = (
    '① 重启平台后重试；② 更新或重装对应数据库驱动/JDK，确认位数与平台一致；'
    '③ 检查系统内存是否充足、安全软件是否拦截原生 DLL；④ 若持续复现，请保留下方日志反馈。'
)


def _diagnose_subprocess_exit(rc, db_type=None):
    """返回子进程崩溃的可读诊断；正常退出码或非崩溃错误返回 None。

    Windows 的 NTSTATUS 与 POSIX 的 signal 都代表原生层异常终止——这类退出
    不会经过 CLI 的异常兜底，所以没有结果行可读，只能靠退出码定位方向。
    """
    try:
        code = int(rc)
    except (TypeError, ValueError):
        return None
    if code == 0:
        return None
    if os.name == 'nt':
        code &= 0xFFFFFFFF
        item = _SUBPROC_NTSTATUS_DIAG.get(code)
        if not item:
            return None
        label, cause = item
        hexcode = '0x%08X' % code
    else:
        if code > 0:
            return None  # 业务错误退出：CLI 自己会写结果行
        item = _SUBPROC_SIGNAL_DIAG.get(-code)
        if not item:
            return None
        label, cause = item
        hexcode = 'signal %d' % (-code)
    advice = (_ORACLE_CRASH_ADVICE if str(db_type or '').lower().startswith('oracle')
              else _GENERIC_CRASH_ADVICE)
    return (f'退出码 {rc}（{hexcode} {label}）。\n'
            f'可能原因：{cause}。\n'
            f'处理建议：{advice}')


def _jdbc_cli_command():
    """返回启动隔离 CLI 的命令行。

    冻结态：``<dbcheck.exe> --jdbc-test-cli``（web_ui.py 在单实例锁之前拦截）；
    开发态：``<python> modules/jdbc_test_cli.py``。
    """
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--jdbc-test-cli']
    return [sys.executable, os.path.join(str(PROJECT_ROOT), 'modules', 'jdbc_test_cli.py')]


def run_jdbc_test_subprocess(db_type, data, extra_kwargs=None, timeout=JDBC_TEST_TIMEOUT):
    """在独立进程中执行一次 JDBC 连接测试。

    Args:
        db_type: 'hgdb' | 'db2' | 'sqlserver_jdbc'
        data: 前端提交的连接参数 dict（host/port/user/password ...）
        extra_kwargs: 透传给插件 test_connection 的关键字参数
        timeout: 硬超时（秒），超时即杀进程树

    Returns:
        (ok: bool, msg: str)
    """
    import subprocess as _sp
    import tempfile as _tf
    from modules.jdbc_test_cli import RESULT_PREFIX

    # 子进程只从 kwargs 读取 database（见 jdbc_test_cli._test_*_jdbc）。历史实现
    # 在 payload 里只透传 host/port/user/password，调用方放在 data['database'] 的
    # 用户指定库名被静默丢弃 → 测试连接总连到各类型默认库（MySQL 系为 mysql）。
    # 在此统一补齐；显式 extra_kwargs['database'] 优先（OceanBase 会用空串表示
    # 不指定库），且拷贝一份避免污染调用方的字典。
    _kwargs = dict(extra_kwargs or {})
    if 'database' not in _kwargs and data.get('database'):
        _kwargs['database'] = data['database']

    payload = {
        'db_type': db_type,
        'host': data.get('host'),
        'port': data.get('port'),
        'user': data.get('user'),
        'password': data.get('password'),
        'kwargs': _kwargs,
    }

    # 参数走 stdin 临时文件而非命令行：避免密码出现在进程列表/任务管理器里；
    # 输出走临时文件而非管道：管道满会阻塞子进程，且读管道会阻塞 gevent hub。
    _in_fd, _in_path = _tf.mkstemp(prefix='dbc_jdbc_in_', suffix='.json')
    _out_fd, _out_path = _tf.mkstemp(prefix='dbc_jdbc_out_', suffix='.log')
    os.close(_out_fd)
    proc = None
    try:
        with os.fdopen(_in_fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=True)

        env = os.environ.copy()
        env['DBCheck_NO_GEVENT_PATCH'] = '1'   # 子进程绝不能被 monkey-patch
        env['PYTHONIOENCODING'] = 'utf-8'

        _kw = {}
        if os.name == 'nt':
            # CREATE_NO_WINDOW：冻结版是控制台程序，不加会闪黑框
            _kw['creationflags'] = (getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
                                    | getattr(_sp, 'CREATE_NEW_PROCESS_GROUP', 0x00000200))
        else:
            _kw['start_new_session'] = True  # 独立进程组，便于整树 kill

        with open(_in_path, 'r', encoding='utf-8') as fin, \
                open(_out_path, 'w', encoding='utf-8', errors='replace') as fout:
            proc = _sp.Popen(_jdbc_cli_command(), stdin=fin, stdout=fout,
                             stderr=_sp.STDOUT, env=env, cwd=str(PROJECT_ROOT), **_kw)
            # 注册到活跃子进程表：主进程退出时整树清理（同步等待中遇 Ctrl+C 同样要杀）
            with _ACTIVE_PROCS_LOCK:
                _ACTIVE_PROCS.add(proc)
            try:
                from modules.core.proc_registry import register_proc
                register_proc(proc)
            except Exception:
                pass

            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    _kill_process_tree(proc)
                    # 附带子进程日志尾段：里程碑打印（如 oracle thin/thick 阶段）
                    # 能直接暴露卡在哪一步，而非只有一句笼统超时
                    _tail = ''
                    try:
                        with open(_out_path, 'r', encoding='utf-8', errors='replace') as _f:
                            _tail = (_f.read() or '')[-500:].strip()
                    except OSError:
                        pass
                    return False, (f'连接测试超时（已超过 {timeout} 秒）。'
                                   f'请检查主机地址、端口与网络连通性，'
                                   f'并确认 JDBC 驱动 jar 与 Java 运行环境已就绪。'
                                   + (f'\n\n子进程日志尾段：\n{_tail}' if _tail else ''))
                _cooperative_sleep(0.05)

        # 子进程可能在写完结果后才退出，输出文件此时已完整
        try:
            with open(_out_path, 'r', encoding='utf-8', errors='replace') as f:
                out = f.read()
        except Exception:
            out = ''

        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith(RESULT_PREFIX):
                try:
                    r = json.loads(line[len(RESULT_PREFIX):])
                    return bool(r.get('ok')), str(r.get('msg') or '')
                except Exception as e:  # noqa: BLE001
                    return False, f'连接测试结果解析失败: {e}'

        tail = (out or '').strip().splitlines()[-5:]
        diag = _diagnose_subprocess_exit(proc.returncode, db_type)
        msg = ('连接测试子进程未返回结果。' + diag) if diag else (
            '连接测试子进程未返回结果'
            + (f'（退出码 {proc.returncode}）' if proc.returncode is not None else ''))
        if tail:
            msg += '\n\n子进程日志尾段：\n' + '\n'.join(tail)
        return False, msg
    except Exception as e:  # noqa: BLE001
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc)
        return False, f'连接测试子进程启动失败: {e}'
    finally:
        with _ACTIVE_PROCS_LOCK:
            if proc is not None:
                _ACTIVE_PROCS.discard(proc)
        try:
            from modules.core.proc_registry import unregister_proc
            unregister_proc(proc)
        except Exception:
            pass
        for _p in (_in_path, _out_path):
            try:
                os.remove(_p)
            except Exception:
                pass


def _jdbc_editor_cli_command():
    """返回启动 SQL 编辑器 JDBC 隔离 CLI 的命令行。

    冻结态：``<dbcheck.exe> --jdbc-editor-cli``（web_ui.py 在单实例锁之前拦截）；
    开发态：``<python> modules/jdbc_editor_cli.py``。
    """
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--jdbc-editor-cli']
    return [sys.executable, os.path.join(str(PROJECT_ROOT), 'modules', 'jdbc_editor_cli.py')]


class _SubprocessResultCursor:
    """把隔离子进程返回的 JSON 结果包装成 DB-API 风格游标。

    子进程已一次性取回数据并关闭连接，故 ``has_more`` 恒为 False（不保留游标
    翻页），这对 SQL 编辑器是合理取舍：绝不为翻页而把 JVM 留在 gevent 主进程。
    """

    def __init__(self, result):
        self.description = tuple((c, None, None, None, None, None, None)
                                 for c in (result.get('columns') or []))
        self._rows = [tuple(r) if not isinstance(r, dict) else r
                      for r in (result.get('rows') or [])]
        self.rowcount = int(result.get('affected') or 0)

    def fetchall(self):
        return self._rows

    def fetchmany(self, size=200):
        return self._rows[:size]

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def close(self):
        pass


class _SubprocessResultConnection:
    """与 _SubprocessResultCursor 配套的空连接（无实际 JDBC 资源）。"""

    def __init__(self, result):
        self._result = result

    def cursor(self):
        return _SubprocessResultCursor(self._result)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def run_jdbc_editor_subprocess(db_type, db_info, operation,
                               database='', sql='', params=None,
                               fetch_size=200, timeout=30):
    """在隔离子进程中执行 SQL 编辑器的 JDBC 操作（主进程绝不启动 JVM）。

    ⚠️ 硬性约束：web 主进程跑在 gevent 上，JVM 原生线程会钉死 gevent hub 导致
    **整个 Web UI 冻结**；因此 oracle_jdbc / db2 / clickhouse / gbase 这类
    JPype 数据源必须走本函数，不能在主进程直接 get_connection()。

    参数经 stdin 临时文件传入（密码不进进程列表），输出走临时文件（管道满会
    阻塞子进程）；超时直接杀整棵进程树。

    Args:
        db_type: 'oracle_jdbc' | 'db2' | 'clickhouse' | 'gbase'
        db_info: 含密码的连接参数 dict
        operation: 'databases' | 'objects' | 'query' | 'execute'
        database: 库名（objects/query 用）
        sql: query/execute 的 SQL
        params: 可选绑定参数
        fetch_size: 单次最多取行数
        timeout: 硬超时秒数

    Returns:
        dict: {'ok': True, ...} 或 {'ok': False, 'error': ...}
    """
    import subprocess as _sp
    import tempfile as _tf
    from modules.jdbc_editor_cli import RESULT_PREFIX

    payload = {
        'db_type': db_type,
        'db_info': db_info,
        'operation': operation,
        'database': database,
        'sql': sql,
        'params': params,
        'fetch_size': int(fetch_size or 200),
    }

    in_fd, in_path = _tf.mkstemp(prefix='dbc_ed_in_', suffix='.json')
    out_fd, out_path = _tf.mkstemp(prefix='dbc_ed_out_', suffix='.log')
    os.close(out_fd)
    proc = None
    try:
        with os.fdopen(in_fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=True)

        env = os.environ.copy()
        env['DBCheck_NO_GEVENT_PATCH'] = '1'   # 子进程绝不能被 monkey-patch
        env['PYTHONIOENCODING'] = 'utf-8'
        _kw = {}
        if os.name == 'nt':
            _kw['creationflags'] = (getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
                                    | getattr(_sp, 'CREATE_NEW_PROCESS_GROUP', 0x00000200))
        else:
            _kw['start_new_session'] = True

        with open(in_path, 'r', encoding='utf-8') as fin, \
                open(out_path, 'w', encoding='utf-8', errors='replace') as fout:
            proc = _sp.Popen(_jdbc_editor_cli_command(), stdin=fin, stdout=fout,
                             stderr=_sp.STDOUT, env=env, cwd=str(PROJECT_ROOT), **_kw)
            with _ACTIVE_PROCS_LOCK:
                _ACTIVE_PROCS.add(proc)
            try:
                from modules.core.proc_registry import register_proc
                register_proc(proc)
            except Exception:
                pass

            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    _kill_process_tree(proc)
                    return {'ok': False,
                            'error': 'SQL 编辑器 JDBC 执行超时（超过 %d 秒），已终止子进程。'
                                     '请检查网络与数据库连通性。' % timeout}
                _cooperative_sleep(0.05)

        try:
            with open(out_path, 'r', encoding='utf-8', errors='replace') as f:
                out = f.read()
        except Exception:
            out = ''

        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith(RESULT_PREFIX):
                try:
                    return json.loads(line[len(RESULT_PREFIX):])
                except Exception as e:  # noqa: BLE001
                    return {'ok': False, 'error': 'SQL 编辑器子进程结果解析失败: %s' % e}

        tail = (out or '').strip().splitlines()[-5:]
        diag = _diagnose_subprocess_exit(proc.returncode, (payload or {}).get('db_type'))
        error = ('JDBC 子进程未返回结果。' + diag) if diag else (
            'JDBC 子进程未返回结果'
            + (f'（退出码 {proc.returncode}）' if proc.returncode is not None else ''))
        if tail:
            error += '\n\n子进程日志尾段：\n' + '\n'.join(tail)
        return {'ok': False, 'error': error}
    except Exception as e:  # noqa: BLE001
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc)
        return {'ok': False, 'error': 'JDBC 子进程启动失败: %s' % e}
    finally:
        with _ACTIVE_PROCS_LOCK:
            if proc is not None:
                _ACTIVE_PROCS.discard(proc)
        try:
            from modules.core.proc_registry import unregister_proc
            unregister_proc(proc)
        except Exception:
            pass
        for _p in (in_path, out_path):
            try:
                os.remove(_p)
            except Exception:
                pass


def _insp_cli_command():
    """返回启动隔离巡检 CLI 的命令行（复用与 JDBC 测试 CLI 相同模式）。"""
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--jdbc-inspection-cli']
    return [sys.executable, os.path.join(str(PROJECT_ROOT), 'modules', 'jdbc_inspection_cli.py')]


def _run_inspection_subprocess(task_id, db_type, db_info, inspector_name,
                               template_id=None, chapter_ids=None,
                               timeout=JDBC_INSPECTION_TIMEOUT):
    """在独立子进程中执行整条 JDBC 巡检任务。

    主进程只负责 spawn 子进程、读取 stdout 事件行并通过 socketio 转发给前端；
    等待期间用协作式睡眠让出 gevent hub，界面始终可响应。JVM 只活在子进程里，
    即使原生线程死锁，主进程也不受影响，且可在超时时直接杀进程树。

    Args:
        task_id: 任务 UUID
        db_type: 数据库类型，需在 JVM_INSPECTION_DB_TYPES 中
        db_info: 连接信息 dict（同 api_start_inspection 构造）
        inspector_name: 巡检人名称
        template_id: 模板 ID
        chapter_ids: 章节 ID 列表或 None
        timeout: 硬超时秒数，默认 1 小时
    """
    import subprocess as _sp
    import tempfile as _tf
    from modules.jdbc_inspection_cli import RESULT_PREFIX, DONE_PREFIX

    payload = {
        'task_id': task_id,
        'db_type': db_type,
        'db_info': db_info,
        'inspector_name': inspector_name,
        'template_id': template_id,
        'chapter_ids': chapter_ids,
    }

    _in_fd, _in_path = _tf.mkstemp(prefix='dbc_jdbc_insp_in_', suffix='.json')
    _out_fd, _out_path = _tf.mkstemp(prefix='dbc_jdbc_insp_out_', suffix='.log')
    os.close(_out_fd)
    proc = None

    def _forward_event(event, data):
        """把子进程事件转发到前端并写入本地任务日志。"""
        try:
            socketio.emit(event, data, room=task_id)
        except Exception:
            pass
        task = tasks.get(task_id)
        if task is not None:
            if event == 'log' and isinstance(data, dict):
                msg = data.get('msg', '')
                if msg:
                    task.setdefault('log', []).append(msg)
            elif event == 'done':
                task['status'] = 'done'
                task.setdefault('report_path', data.get('report_path'))
                task.setdefault('ai_advice', data.get('ai_advice'))
            elif event == 'error':
                task['status'] = 'error'
                task['error_msg'] = data.get('msg', '')

    try:
        with os.fdopen(_in_fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=True)

        env = os.environ.copy()
        env['DBCheck_NO_GEVENT_PATCH'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'

        _kw = {}
        if os.name == 'nt':
            _kw['creationflags'] = (getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
                                    | getattr(_sp, 'CREATE_NEW_PROCESS_GROUP', 0x00000200))
        else:
            _kw['start_new_session'] = True

        with open(_in_path, 'r', encoding='utf-8') as fin, \
                open(_out_path, 'w', encoding='utf-8', errors='replace') as fout:
            proc = _sp.Popen(_insp_cli_command(), stdin=fin, stdout=fout,
                             stderr=_sp.STDOUT, env=env, cwd=str(PROJECT_ROOT), **_kw)
            # 注册到活跃子进程表：主进程 Ctrl+C 退出时整树清理，防 JVM 孤儿残留
            with _ACTIVE_PROCS_LOCK:
                _ACTIVE_PROCS.add(proc)
            try:
                from modules.core.proc_registry import register_proc
                register_proc(proc)
            except Exception:
                pass

        # ── 流式转发：轮询期间增量读取临时文件，实时把日志推给前端 ──
        # 之前是「等子进程退出后整文件读取」，导致前端日志全部堆积到巡检结束才弹出。
        # 子进程每行都 flush()，临时文件随巡检推进实时增长；这里每 0.1s 增量读取
        # 新增行并转发，日志即可与后端执行同步显示，而非结束时一次性爆发。
        done_seen = False
        _processed_lines = 0

        def _handle_line(_ln):
            nonlocal done_seen
            _ln = _ln.strip()
            if not _ln:
                return
            if _ln.startswith(RESULT_PREFIX):
                try:
                    _ev = json.loads(_ln[len(RESULT_PREFIX):])
                    _forward_event(_ev.get('event'), _ev.get('data'))
                    if _ev.get('event') == 'done':
                        done_seen = True
                except Exception:
                    pass
            elif _ln.startswith(DONE_PREFIX):
                try:
                    _final = json.loads(_ln[len(DONE_PREFIX):])
                    _t = tasks.get(task_id)
                    if _t:
                        _t['status'] = _final.get('status', _t.get('status', 'done'))
                        _t['report_path'] = _final.get('report_path') or _t.get('report_path')
                        _t['ai_advice'] = _final.get('ai_advice') or _t.get('ai_advice')
                        _t['error_msg'] = _final.get('error_msg') or _t.get('error_msg')
                        # 子进程内存独立，以下字段必须由结束行同步回主进程，
                        # 否则 /api/task_status 返回空 result → 前端健康评分 0、结果不展示。
                        if _final.get('result') is not None:
                            _t['result'] = _final['result']
                        if _final.get('auto_analyze') is not None:
                            _t['auto_analyze'] = _final['auto_analyze']
                        if _final.get('report_file'):
                            _t['report_file'] = _final['report_file']
                        if _final.get('report_name'):
                            _t['report_name'] = _final['report_name']
                except Exception:
                    pass

        def _drain_new():
            nonlocal _processed_lines
            try:
                with open(_out_path, 'r', encoding='utf-8', errors='replace') as _f:
                    _text = _f.read()
            except Exception:
                return  # 子进程仍持有文件写入句柄，偶发共享冲突时下一轮重试
            # 始终丢弃末段元素：它要么是结尾空串（整文件以 \n 结束），
            # 要么是尚未写完的半行；真正的完整行都在它之前，避免漏转发/重复。
            _parts = _text.split('\n')[:-1]
            for _ln in _parts[_processed_lines:]:
                _handle_line(_ln)
            _processed_lines = len(_parts)

        deadline = time.monotonic() + timeout
        while True:
            _drain_new()
            if done_seen:
                break
            if proc.poll() is not None:
                _drain_new()  # 子进程已退出：再收尾读取一次确保不丢尾部日志
                break
            if time.monotonic() >= deadline:
                _kill_process_tree(proc)
                err_msg = (f'巡检任务超时（已超过 {timeout} 秒）。'
                           f'请检查目标数据库是否可连接，或 JVM/JDBC 驱动环境是否正常。')
                _forward_event('error', {'msg': err_msg})
                _forward_event('done', {'msg': err_msg, 'task_id': task_id})
                task = tasks.get(task_id)
                if task:
                    task['status'] = 'error'
                    task['error_msg'] = err_msg
                return
            _cooperative_sleep(0.1)

        if not done_seen:
            err_msg = '巡检子进程未返回结束事件'
            _forward_event('error', {'msg': err_msg})
            _forward_event('done', {'msg': err_msg, 'task_id': task_id})
            task = tasks.get(task_id)
            if task:
                task['status'] = 'error'
                task['error_msg'] = err_msg

    except Exception as e:
        err_msg = f'巡检子进程启动失败: {e}'
        _forward_event('error', {'msg': err_msg})
        _forward_event('done', {'msg': err_msg, 'task_id': task_id})
        task = tasks.get(task_id)
        if task:
            task['status'] = 'error'
            task['error_msg'] = err_msg
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc)
    finally:
        with _ACTIVE_PROCS_LOCK:
            if proc is not None:
                _ACTIVE_PROCS.discard(proc)
        try:
            from modules.core.proc_registry import unregister_proc
            unregister_proc(proc)
        except Exception:
            pass
        for _p in (_in_path, _out_path):
            try:
                os.remove(_p)
            except Exception:
                pass


def _jdbc_conn_result(ok, msg, flavor, db_type):
    """把 (ok, msg) 归一为两种 flavor 各自的响应结构。"""
    if flavor == 'regular':
        return {'ok': bool(ok), 'msg': msg}
    if ok:
        return {'ok': True, 'message': msg}
    return {'ok': False, 'error': msg or f'{db_type} 连接测试失败'}


def _ct_hgdb(data, flavor):
    """HGDB（瀚高）JDBC 连接测试 —— 走子进程隔离。

    此前 hgdb 未注册测试器，落到 _plugin_conn_fallback 在主进程内起 JVM，
    是「点测试连接界面卡死」的直接来源之一。
    """
    _kwargs = dict(database=data.get('database', '') or '',
                   jdbc_url=data.get('jdbc_url') or None,
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('hgdb', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'hgdb')


def _ct_oracle_jdbc(data, flavor):
    """Oracle (JDBC) 连接测试 —— 走子进程隔离。

    与 hgdb/db2/sqlserver_jdbc 同源：oracle_jdbc 依赖 JPype 在进程内启动 JVM，
    若在主进程（已被 gevent monkey-patch）里发起连接，hub 会被原生线程钉死、
    HTTP 响应写不回，表现为「点测试连接后整个界面卡死」。此前 oracle_jdbc 既
    未加入 JDBC_SUBPROCESS_DB_TYPES、也未注册连接测试器，落到插件回退在主进程
    起 JVM，正是本 bug 的直接原因。隔离到干净子进程后即可正常返回。
    """
    _kwargs = dict(
        service_name=data.get('service_name', '') or 'ORCL',
        sysdba=bool(data.get('sysdba', False)),
        jdbc_url=data.get('jdbc_url') or None,
        driver_version=data.get('driver_version') or None,
        use_sid=bool(data.get('use_sid', False)),
    )
    ok, msg = run_jdbc_test_subprocess('oracle_jdbc', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'Oracle (JDBC)')


def _ct_clickhouse(data, flavor):
    """ClickHouse (JDBC) 连接测试 —— 走子进程隔离。

    与 oracle_jdbc 同源问题：clickhouse_jdbc 插件依赖 JPype 启 JVM，主进程
    （gevent monkey-patch）内执行会钉死 hub。此前该类型未注册 tester，落到
    _plugin_conn_fallback 的主进程路径 → 点测试连接界面卡死。统一收口子进程。
    """
    _kwargs = dict(database=data.get('database', '') or 'default',
                   jdbc_url=data.get('jdbc_url') or None,
                   ssl=bool(data.get('ssl', False)),
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('clickhouse', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'ClickHouse (JDBC)')


def _ct_uxdb(data, flavor):
    """UXDB (JDBC) 连接测试 —— 走子进程隔离（JPype 启 JVM 钉死 gevent hub）。"""
    _kwargs = dict(database=data.get('database', ''),
                   jdbc_url=data.get('jdbc_url') or None,
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('uxdb', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'UXDB (JDBC)')


def _ct_vastbase(data, flavor):
    """Vastbase G100 (JDBC) 连接测试 —— 走子进程隔离（JPype 启 JVM 钉死 gevent hub）。

    与 uxdb 同源：vastbase 是 JPype 插件型 db_type（无 _jdbc 后缀），若不注册
    tester，_plugin_conn_fallback 的 *_jdbc 守卫拦不住它 → 在主进程（gevent
    monkey-patch）内 startJVM，原生线程钉死 hub，前端表现为「测试连接中」永远
    不返回。收口子进程隔离后即可正常返回。
    """
    _kwargs = dict(database=data.get('database', ''),
                   jdbc_url=data.get('jdbc_url') or None,
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('vastbase', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'Vastbase (JDBC)')


def _ct_db2(data, flavor):
    _kwargs = dict(database=data.get('database', ''),
                   jdbc_url=data.get('jdbc_url') or None,
                   ssl=bool(data.get('ssl', False)),
                   driver_version=data.get('driver_version') or None)
    ok, msg = run_jdbc_test_subprocess('db2', data, _kwargs)
    return _jdbc_conn_result(ok, msg, flavor, 'db2')


def _plugin_conn_fallback(data, flavor):
    """未知/未注册类型的连接测试兜底（复用既有 test_plugin_connection）。"""
    db_type = data.get('db_type')
    _kwargs = dict(service_name=data.get('service_name', ''),
                   sysdba=bool(data.get('sysdba', False)),
                   jdbc_url=data.get('jdbc_url') or None,
                   driver_version=data.get('driver_version') or None)
    # 防御性守卫：任何 *_jdbc 类型若未注册到 CONNECTION_TESTERS，绝不在主进程
    # 调插件的 test_connection——那会在 gevent 进程内 startJVM，原生线程钉死 hub
    # 导致整个 Web 界面卡死。一律降级到子进程隔离测试：jdbc_test_cli 按 db_type
    # 分发，未知类型返回干净的错误 JSON，主进程始终保持响应，绝不冻结。
    if db_type and db_type.endswith('_jdbc') and db_type not in CONNECTION_TESTERS:
        ok, msg = run_jdbc_test_subprocess(db_type, data, _kwargs)
        if flavor == 'regular':
            result = {'ok': ok, 'msg': msg}
            result.update(_parse_plugin_conn_result(db_type, ok, msg))
            return result
        return {'ok': ok, 'message': msg} if ok else {'ok': False, 'error': msg}
    if flavor == 'regular':
        ok, msg = test_plugin_connection(db_type, data['host'], data['port'], data['user'],
                                         data['password'], **_kwargs)
        if ok is not None:
            result = {'ok': ok, 'msg': msg}
            result.update(_parse_plugin_conn_result(db_type, ok, msg))
            return result
        return {'ok': False, 'msg': _t('webui.err_unknown_db_type')}
    ok, msg = test_plugin_connection(db_type, data['host'], data['port'], data['user'],
                                     data['password'], **_kwargs)
    if ok:
        return {'ok': True, 'message': msg}
    return {'ok': False, 'error': msg} if msg else \
        {'ok': False, 'error': f"不支持的数据库类型: {db_type}"}


def _dispatch_conn_test(db_type, data, flavor):
    """统一连接测试分发：注册表 -> 插件 connect_test 复用 -> 兜底。

    返回响应 dict；若所有路径都无法处理返回 None（调用方应返回未知类型错误）。
    """
    tester = CONNECTION_TESTERS.get(db_type)
    if tester:
        return tester(data, flavor)
    meta = get_db_meta(db_type)
    rt = resolve_connection_tester(meta) if meta else None
    if rt:
        return rt(data, flavor)
    return _plugin_conn_fallback(data, flavor)


def _conn_test_with_timeout(db_type, data, flavor, timeout=None):
    """在独立 OS 线程中执行连接测试，规避 C 层 DB 驱动（oracledb / dmPython /
    psycopg2 / pyodbc）在 gevent 模式下阻塞事件循环 hub，导致响应写不回、
    前端报 `Failed to fetch` 的问题。

    gevent 的 monkey-patch 拦截不到这些驱动的 C 层 socket 调用，故在其阻塞期间
    hub 被钉死、当前请求的响应无法写回；浏览器侧等到自身超时即 `Failed to fetch`。
    把测试放进真实 OS 线程后，hub 可正常让出，超时（或驱动自身无超时导致的长时间
    挂起）都会被本函数兜底为明确的错误 JSON，而非让前端挂死。

    Args:
        timeout: 兜底超时秒数。缺省按类型自适应——JDBC 子进程类型需要覆盖
            JVM 冷启动，故留出比 JDBC_TEST_TIMEOUT 更宽的余量，确保内层
            子进程超时（可给出精确原因）先于外层线程超时触发。

    SSH 隧道：若请求携带 ``ssh_info``（或扁平 ssh_* 字段）且显式开启 ``ssh_tunnel``
    并配置了 ``ssh_host``，则先在本地开 ``127.0.0.1:local_port`` 转发到数据库真实
    地址，并把 ``data['host']/data['port']`` 改写为隧道端点。下游 regular(JDBC 子
    进程) 与 pro(原生驱动) 两条链路都从 ``data`` 读取 host/port，因此自动经由隧道，
    无需各自改造——与 ``BaseInspectionEngine`` 保持一致。
    """
    # ── SSH 隧道（数据库连接经跳板机本地端口转发）──────────────────────────
    _tunnel = None
    try:
        from modules.ssh.tunnel_helper import build_db_ssh_tunnel
        _ssh_info = data.get('ssh_info') or {}
        if not _ssh_info:
            # 兼容前端扁平 ssh_* 字段（数据源模态框测试连接走这里）
            _ssh_info = {k: data[k] for k in ('ssh_host', 'ssh_port', 'ssh_user',
                                             'ssh_password', 'ssh_key_file',
                                             'ssh_key_password', 'ssh_tunnel') if k in data}
        _tunnel, _ch, _cp = build_db_ssh_tunnel(
            _ssh_info, data.get('host'), data.get('port'))
        if _tunnel is not None:
            data['host'] = _ch
            data['port'] = int(_cp)
    except Exception as _te:  # noqa: BLE001 - 隧道失败需转成清晰报错，不静默回退
        return {'ok': False, 'error': f'SSH 隧道建立失败：{_te}'}

    if timeout is None:
        timeout = (JDBC_TEST_TIMEOUT + 10) if db_type in JDBC_SUBPROCESS_DB_TYPES else 20
    result = {}
    done = threading.Event()

    def _runner():
        try:
            r = _dispatch_conn_test(db_type, data, flavor)
            result['value'] = r if r is not None else {
                'ok': False, 'error': f'不支持的数据库类型: {db_type}'}
        except Exception as e:  # noqa: BLE001 - 连接测试异常需转成前端可读错误
            result['value'] = {'ok': False, 'error': str(e)}
        finally:
            done.set()

    t = threading.Thread(target=_runner, daemon=True)
    t.start()

    # 协作式等待：本进程未执行 gevent monkey-patch，直接 done.wait(timeout) 是真实
    # OS 级阻塞，会把 gevent hub 钉死整整 timeout 秒——期间所有请求（含其它页面、
    # WebSocket 心跳）全部停摆，用户看到的就是「整个界面卡死」。
    # 改为轮询 + 主动让出执行权后，等待期间界面保持可用。
    try:
        _deadline = time.monotonic() + timeout
        while not done.is_set():
            if time.monotonic() >= _deadline:
                return {'ok': False,
                        'error': f'连接测试超时（已超过 {timeout} 秒），请检查主机地址、端口与网络连通性'}
            _cooperative_sleep(0.05)
        return result.get('value', {'ok': False, 'error': '连接测试未返回结果'})
    finally:
        # 隧道在父进程常驻转发线程，必须与本次测试请求同生命周期：无论成功/失败/
        # 超时都关闭，避免本地端口与 paramiko 连接泄漏。
        if _tunnel is not None:
            try:
                _tunnel.close()
            except Exception:
                pass


# 注册内置类型与已知特殊插件的连接测试处理器
register_connection_tester('mysql', _ct_mysql)
register_connection_tester('mariadb', _ct_mariadb)
register_connection_tester('oceanbase', _ct_oceanbase)
register_connection_tester('pg', _ct_pg)
register_connection_tester('ivorysql', _ct_ivorysql)
register_connection_tester('halodb', _ct_halodb)
register_connection_tester('kingbase', _ct_kingbase)
register_connection_tester('oracle', _ct_oracle)
register_connection_tester('dm', _ct_dm)
register_connection_tester('sqlserver', _ct_sqlserver)
register_connection_tester('tidb', _ct_tidb)
register_connection_tester('starrocks', _ct_starrocks)
register_connection_tester('yashandb', _ct_yashandb)
register_connection_tester('gbase', _ct_gbase)
register_connection_tester('redis', _ct_redis)
register_connection_tester('redis-cluster', _ct_redis)
register_connection_tester('mongodb', _ct_mongodb)
register_connection_tester('db2', _ct_db2)
register_connection_tester('sqlserver_jdbc', _ct_sqlserver_jdbc)
# hgdb 此前未注册 → 落到 _plugin_conn_fallback 在主进程内起 JVM 导致界面卡死
register_connection_tester('hgdb', _ct_hgdb)
# oracle_jdbc 同理：必须隔离到子进程，否则 JPype/JVM 在 monkey-patch 进程内冻结 hub
register_connection_tester('oracle_jdbc', _ct_oracle_jdbc)
# clickhouse / uxdb 同为 JPype 插件，此前未注册 tester → 主进程起 JVM 卡死，收口子进程
register_connection_tester('clickhouse', _ct_clickhouse)
register_connection_tester('uxdb', _ct_uxdb)
# vastbase 同为 JPype 插件型（无 _jdbc 后缀，fallback 守卫拦不住），必须注册子进程 tester
register_connection_tester('vastbase', _ct_vastbase)


def test_ssh_connection(host, port=22, username='root', password=None, key_file=None, key_password=None):
    """测试 SSH 连接，返回 (ok: bool, msg: str)"""
    try:
        import paramiko
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        if key_file and os.path.isfile(key_file):
            pkey = paramiko.RSAKey.from_private_key_file(key_file, key_password)
            client.connect(hostname=host, port=int(port), username=username,
                           pkey=pkey, timeout=10, look_for_keys=False, allow_agent=False,
                           disabled_algorithms={'pubkeys': ['ssh-rsa']})
        elif password is not None:
            client.connect(hostname=host, port=int(port), username=username,
                           password=password, timeout=10, look_for_keys=False, allow_agent=False,
                           disabled_algorithms={'pubkeys': ['ssh-rsa']})
        else:
            try:
                client.connect(hostname=host, port=int(port), username=username,
                               timeout=10, look_for_keys=False, allow_agent=False,
                               disabled_algorithms={'pubkeys': ['ssh-rsa']})
            except paramiko.AuthenticationException:
                return True, _t('webui.ssh_reachable_auth_fail')
        client.close()
        return True, _t('webui.ssh_ok')

    except Exception as e:
        err_msg = str(e)
        if "timed out" in err_msg.lower() or "connection refused" in err_msg.lower():
            return False, _t('webui.ssh_refused').format(err=err_msg)
        return False, _t('webui.ssh_fail').format(err=err_msg)


# ── 路由 ────────────────────────────────────────────────────
@app.route('/')
def index():
    """首页 - 需要登录（Flask session 或 RBAC JWT 均可）"""
    # 检查登录状态（Flask session 或 RBAC token）
    from flask import session, redirect, request
    user_id = session.get('user_id')
    if not user_id:
        # Cookie 未携带时，允许前端登录后通过 ?token= 携带 JWT 一次性建立会话，
        # 解决部分浏览器 / 跨主机(localhost↔127.0.0.1)场景下同源 Cookie 未被发送、
        # 导致登录成功后又被服务端守卫 302 踢回登录页的循环问题。
        tok = request.args.get('token', '') or ''
        if not tok and request.headers.get('Authorization', '').startswith('Bearer '):
            tok = request.headers['Authorization'].split(' ', 1)[1]
        if tok:
            try:
                from modules.user_management.utils.jwt_util import decode_token
                payload = decode_token(tok)
                user_id = payload.get('user_id')
                if user_id:
                    session['user_id'] = user_id
                    session['username'] = payload.get('username', '')
                    session['user_roles'] = payload.get('roles', [])
                    session['is_admin'] = 'admin' in payload.get('roles', [])
                    # 与 /api/um/auth/login 保持同一套会话字段（旧模块读 role）
                    _token_roles = payload.get('roles', [])
                    session['role'] = _token_roles[0] if _token_roles else 'user'
                    # 显式标记 session 已修改，确保本次 ?token= 兑换后 Set-Cookie 一定下发，
                    # 避免某些 Flask 版本/配置下因未检测到变更而不写入会话 Cookie。
                    session.modified = True
            except Exception:
                user_id = None
        if not user_id:
            return redirect(ctx_url('/um/login'))
    
    # 获取用户角色信息（直接从 session 读，登录时已写入）
    is_admin = session.get('is_admin', False)
    user_role = 'admin' if is_admin else 'user'
    print(f'[DEBUG] index(): user_id={session.get("user_id")}, is_admin={is_admin}, user_role={user_role}', flush=True)
    # 注入当前语言到前端（页面加载时就知道语言，无需额外请求）
    try:
        from i18n import get_lang, get_all_translations, get_language_display
        lang = get_lang()
        i18n_data = get_all_translations(lang)
    except Exception:
        lang = 'zh'
        i18n_data = {}
    # 检测 Pro 模块是否可用
    pro_available = False
    try:
        from modules.pro import is_pro
        pro_available = bool(is_pro())
    except Exception:
        pass
    # 规则引擎：社区版与专业版均可用，独立于 Pro flow
    rules_available = False
    try:
        from modules.pro import get_rule_engine
        get_rule_engine()
        rules_available = True
    except Exception:
        pass
    resp = make_response(render_template('index.html', version=__version__, edition=EDITION, lang=lang, i18n_data=i18n_data,
                           pro_available=pro_available,
                           rules_available=rules_available,
                           admin_token=get_admin_token(),
                           user_role=user_role,
                           product_name=PRODUCT_NAME_EN,
                           product_name_zh=PRODUCT_NAME_ZH,
                           product_full_name=PRODUCT_FULL_NAME,
                           product_tagline=PRODUCT_TAGLINE_EN))
    # 禁止缓存首页模板，避免浏览器复用旧版 index.html（旧 checkLogin 逻辑）导致登录回跳循环
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '0'
    return resp


@app.route('/api/i18n')
def api_i18n():
    """返回当前语言的翻译数据"""
    try:
        from i18n import get_lang, get_all_translations, get_language_display
        lang = get_lang()
        return jsonify({
            'ok': True,
            'lang': lang,
            'display': get_language_display(lang),
            'data': get_all_translations(lang),
        })
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/set_lang', methods=['POST'])
def api_set_lang():
    """设置语言并持久化到 dbc_config.json"""
    data = request.json or {}
    lang = data.get('lang', 'zh')
    try:
        from i18n import set_lang, get_language_display
        set_lang(lang, persist=True)
        return jsonify({'ok': True, 'lang': lang, 'display': get_language_display(lang)})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/reports')
def api_reports():
    try:
        return jsonify(get_reports())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/report_detail/<path:filename>')
def api_report_detail(filename):
    """获取报告详情（用于分享）"""
    try:
        reports_dir = str(paths.REPORTS_DIR)
        fp = os.path.join(reports_dir, filename)
        if not os.path.isfile(fp):
            return jsonify({'ok': False, 'msg': '报告文件不存在'}), 404

        # 从 pro_history.db 获取详情
        result = {'filename': filename, 'db_type': '', 'host': ''}
        try:
            pro_db = str(paths.PRO_DATA_DIR / 'pro_history.db')
            if os.path.isfile(pro_db):
                conn = sqlite3.connect(pro_db)
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='inspection_history'")
                if cursor.fetchone():
                    # 先尝试用 report_path 匹配
                    cursor.execute(
                        "SELECT report_path, auto_analyze, health_score, risk_count, risk_level, db_type, instance_name, inspect_time, host FROM inspection_history WHERE report_path LIKE ?",
                        ('%' + filename,))
                    row = cursor.fetchone()
                    # 如果没找到，尝试用文件名中的时间戳匹配
                    if not row:
                        # 从文件名提取时间戳，如 Oracle巡检报告_192.168.42.220_ORACLE19_20260517212935.docx
                        import re
                        ts_match = re.search(r'(\d{14})', filename)
                        if ts_match:
                            ts = ts_match.group(1)
                            # 转换为 inspect_time 格式: 2026-05-17T21:29:35
                            dt_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[8:10]}:{ts[10:12]}:{ts[12:14]}"
                            cursor.execute(
                                "SELECT report_path, auto_analyze, health_score, risk_count, risk_level, db_type, instance_name, inspect_time, host FROM inspection_history WHERE inspect_time LIKE ? ORDER BY id DESC LIMIT 1",
                                (dt_str[:13] + '%',))
                            row = cursor.fetchone()
                    # 如果还没找到，用最新的记录
                    if not row:
                        cursor.execute(
                            "SELECT report_path, auto_analyze, health_score, risk_count, risk_level, db_type, instance_name, inspect_time, host FROM inspection_history ORDER BY id DESC LIMIT 1")
                        row = cursor.fetchone()
                    if row:
                        report_path, auto_analyze_json, health_score, risk_count, risk_level, db_type_db, instance_name, inspect_time, host = row
                        result['health_score'] = health_score
                        result['risk_level'] = risk_level
                        result['risk_count'] = risk_count
                        result['db_type'] = db_type_db or ''
                        result['host'] = host or ''
                        # 如果 host 为空，尝试从文件名提取 IP
                        if not result['host']:
                            import re
                            _ip_match = re.search(r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})', filename)
                            if _ip_match:
                                result['host'] = _ip_match.group(1)
                        result['inspect_time'] = inspect_time or ''
                        if auto_analyze_json:
                            try:
                                items = json.loads(auto_analyze_json)
                                # auto_analyze 结构: list of dicts with keys col1(描述), col2(等级), col3(建议)
                                # col1/col2/col3 可能存的是 i18n key，需要翻译
                                result['issues'] = [
                                    {'level': _tr(it.get('col2', '')), 'description': _tr(it.get('col1', '')), 'suggestion': _tr(it.get('col3', ''))}
                                    for it in items
                                ]
                            except Exception:
                                pass
                conn.close()
        except Exception:
            pass

        # 推断数据库类型（如果数据库中没有）
        if not result['db_type']:
            result['db_type'] = 'DM8' if 'DM8' in filename or '达梦' in filename else \
                                'Oracle' if 'Oracle' in filename else \
                                'PostgreSQL' if 'PG' in filename or 'PostgreSQL' in filename else 'MySQL'
        if not result['inspect_time']:
            result['inspect_time'] = datetime.datetime.fromtimestamp(os.path.getmtime(fp)).strftime('%Y-%m-%d %H:%M:%S')

        return jsonify({'ok': True, 'result': result})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

@app.route('/api/download/<task_id>')
def api_download_by_task(task_id):
    task = tasks.get(task_id)
    if not task or not task.get('report_file'):
        return "Report not found", 404
    return send_file(task['report_file'], as_attachment=True,
                     download_name=task.get('report_name', 'report.docx'))

@app.route('/api/download_pdf/<task_id>')
def api_download_pdf_by_task(task_id):
    """将巡检报告 DOCX 转换为 PDF 并提供下载（复用 pdf_export.convert_docx_to_pdf）。

    生成的 PDF 会缓存在报告同目录（与 DOCX 同名、扩展名改为 .pdf）。
    再次下载时若 PDF 已存在且比 DOCX 新，则直接复用，无需重复转换。
    """
    task = tasks.get(task_id)
    if not task or not task.get('report_file'):
        return jsonify({'ok': False, 'msg': '未找到对应的巡检任务或报告'}), 404
    docx_path = task['report_file']
    if not os.path.isfile(docx_path):
        return jsonify({'ok': False, 'msg': '报告文件不存在'}), 404

    pdf_path = os.path.splitext(docx_path)[0] + '.pdf'
    # 缓存命中：PDF 已存在且不过期（mtime >= docx）
    if not (os.path.isfile(pdf_path) and os.path.getmtime(pdf_path) >= os.path.getmtime(docx_path)):
        try:
            from modules.web.pdf_export import convert_docx_to_pdf
        except ImportError:
            return jsonify({'ok': False, 'msg': 'PDF 转换模块不可用（pdf_export 未加载）'}), 500
        ok, result = convert_docx_to_pdf(docx_path)
        if not ok:
            return jsonify({
                'ok': False,
                'msg': 'PDF 生成失败：' + str(result) +
                      '。请确认已安装依赖：pip install -r requirements.txt（reportlab / python-docx）。'
            }), 503
        pdf_path = result

    if not os.path.isfile(pdf_path):
        return jsonify({'ok': False, 'msg': 'PDF 文件生成失败'}), 500

    base = task.get('report_name', 'report.docx')
    pdf_name = os.path.splitext(base)[0] + '.pdf'
    return send_file(pdf_path, as_attachment=True, download_name=pdf_name)

@app.route('/api/download_file')
def api_download_file():
    name = request.args.get('name', '')
    reports_dir = str(paths.REPORTS_DIR)
    fp = os.path.join(reports_dir, name)
    if not os.path.isfile(fp):
        return "File not found", 404
    return send_file(fp, as_attachment=True, download_name=name)

@app.route('/api/delete_report', methods=['POST'])
def api_delete_report():
    """删除指定报告文件"""
    try:
        data = request.get_json() or {}
        name = data.get('name', '')
        if not name:
            return jsonify({'ok': False, 'error': _t('webui.reports_delete_name_required')}), 400
        reports_dir = str(paths.REPORTS_DIR)
        fp = os.path.join(reports_dir, name)
        if not os.path.isfile(fp):
            return jsonify({'ok': False, 'error': _t('webui.reports_file_not_found')}), 404
        os.remove(fp)
        # 数据库巡检报告 → 同步删除 history.db 趋势数据
        if not name.startswith('服务器巡检_'):
            try:
                _sync_delete_trend_for_report(name)
            except Exception:
                pass
        # 服务器巡检报告 → 同步删除 server_inspection_history 记录
        else:
            try:
                from modules.server.inspect import delete_server_inspection_by_filename
                delete_server_inspection_by_filename(name)
            except Exception:
                pass
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/history_instances', methods=['GET'])
def api_history_instances():
    """返回历史趋势库中所有已记录（含快照）的数据库实例列表。

    每次巡检完成都会通过 :class:`HistoryManager` 的 ``save_snapshot`` 把关键指标
    写入 ``<base_dir>/data/history.db``（``history_instances`` + ``snapshots``
    两张表），因此趋势实例列表以「历史表」为准即可。

    旧实现曾额外用 ``_parse_report_filename`` 按一组**固定报告前缀**过滤
     ``.docx`` 报告文件，导致 HGDB / DB2 / sqlserver_jdbc / oracle_jdbc 等
    不在前缀表中的实例被整体过滤掉、列表永远为空。趋势分析依赖的是快照数据，
    与 Word 报告文件是否存在无关，故移除该文件级过滤。
    """
    try:
        from modules.inspection.analyzer import HistoryManager
        from modules.access import principal_from_session, filter_visible
        hm = HistoryManager(BASE_DIR)
        user = principal_from_session()
        raw_instances = filter_visible(
            user, hm.list_instances(), 'history_instance', id_key='key')
        instances = [{
            'key': inst.get('key', ''),
            'db_type': inst.get('db_type', ''),
            'host': inst.get('host', ''),
            'port': str(inst.get('port', '')),
            'label': inst.get('label', inst.get('key', '')),
            'snapshot_count': inst.get('snapshots_count', 0),
            'last_time': inst.get('last_time', ''),
            'last_health': inst.get('last_health', _t('webui.health_unknown')),
            'last_risk': inst.get('last_risk', 0),
        } for inst in raw_instances]
        return jsonify({'ok': True, 'instances': instances})
    except Exception as e:
        return jsonify({'ok': False, 'instances': [], 'error': str(e)})

@app.route('/api/trend', methods=['GET'])
def api_trend():
    """返回指定数据库实例的历史趋势数据"""
    db_type = request.args.get('db_type', '')
    host = request.args.get('host', '')
    port = request.args.get('port', '')
    if not host or not port:
        return jsonify({'ok': False, 'error': _t('webui.err_missing_host_port')})
    try:
        from modules.inspection.analyzer import HistoryManager
        from modules.inspection.db_history import _db_key
        from modules.access import principal_from_session, assert_visible
        script_dir = BASE_DIR
        hm = HistoryManager(script_dir)
        # 趋势数据按 host/port 直接取，必须先按历史实例的主键过可见性判定，
        # 否则任何登录用户都能靠猜 host:port 拉到他人的历史指标。
        user = principal_from_session()
        inst_key = _db_key(db_type, host, port)
        ok, err = assert_visible(user, 'history_instance', inst_key)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        trend = hm.get_trend(db_type, host, int(port))
        comparison = hm.get_comparison(db_type, host, int(port))
        return jsonify({'ok': True, 'trend': trend, 'comparison': comparison})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/ai_config', methods=['GET'])
def api_ai_config():
    cfg_path = paths.DBC_CONFIG_PATH
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        ai_cfg = cfg.get('ai', {})
        # 确保返回的配置包含 online_enabled 字段
        ai_cfg.setdefault('online_enabled', False)
        ai_cfg.setdefault('online_backend', 'openai')
        ai_cfg.setdefault('online_api_url', 'https://api.openai.com/v1')
        ai_cfg.setdefault('online_model', 'gpt-4o-mini')
        # 注：本地单用户工具，配置存于本机 dbc_config.json，直接返回真实 api_key
        # 以便前端在重新打开界面时回填已保存的值（不再脱敏成 '***'）。
        return jsonify(ai_cfg)
    return jsonify({
        'enabled': False, 'backend': 'disabled', 'model': '',
        'online_enabled': False, 'online_backend': 'openai',
        'online_api_url': '', 'online_model': '',
        'api_key': '', 'api_url': ''
    })

@app.route('/api/ai_config', methods=['POST'])
def api_save_ai_config():
    data = request.json or {}
    cfg_path = paths.DBC_CONFIG_PATH

    # 加载现有配置作为基础
    existing = {}
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            existing = json.load(f)

    # 获取现有 ai 配置
    ai_existing = existing.get('ai', {})

    # 合并：如果 api_key 为空字符串，保留旧的 api_key（防止误覆盖）
    if 'api_key' in data and not data['api_key'] and ai_existing.get('api_key'):
        data['api_key'] = ai_existing['api_key']

    # 深度合并：保持已有配置中未提交的字段
    for key in ('rag',):
        if key not in data and key in ai_existing:
            data[key] = ai_existing[key]

    # 写回 dbc_config.json 的 ai 字段
    existing['ai'] = data
    with open(cfg_path, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=4)
    return jsonify({'ok': True, 'msg': _t('webui.ai_config_saved')})

# ─── 顶部公告条：内容源在官网，后台定时拉取缓存；断网/无缓存则隐藏 ───
# 拉取走 modules.config.official_json：按 dbcheck.top → raccoonx.cn →
# 123.249.38.153 顺序尝试，任一成功即停；全部失败静默沿用本地缓存。
# 该线程运行于巡检进程，任何 print 都会混入巡检日志，故失败路径零输出。

_ANNOUNCEMENT_REFRESH_INTERVAL = 30 * 60   # 每 30 分钟检查一次官网（与前端重查频率对齐，最坏约 1 小时内感知官网更新）
_ANNOUNCEMENT_FETCH_TIMEOUT = 8            # 单次拉取超时（秒）
_announcement_refresher_started = False
_announcement_refresher_lock = threading.Lock()

def _announcement_valid(cfg):
    """校验公告配置：dict 且含至少一条有效 items（有 text 的 dict）。"""
    if not isinstance(cfg, dict):
        return False
    items = [it for it in (cfg.get('items') or [])
             if isinstance(it, dict) and it.get('text')]
    return bool(items)

def _refresh_announcement_cache():
    """从官网拉取公告配置，成功且内容有变化才原子覆盖本地缓存。

    拉取走多域名静默通道，任何域名均失败时保留旧缓存、绝不写坏文件：
    无缓存时公告条隐藏，有缓存时沿用上次成功结果。全程零输出，避免污染巡检日志。
    内容与现有缓存相同（规范化后）则跳过写盘，30 分钟一次的检查零开销。
    """
    from modules.core.paths import ANNOUNCEMENT_CACHE_JSON
    from modules.config.official_json import fetch_official_json
    cfg, _ = fetch_official_json(
        '/announcement.json', 'DBCheck-Announcement/1.0',
        _ANNOUNCEMENT_FETCH_TIMEOUT, _announcement_valid)
    if cfg is None:
        return  # 所有域名均失败：静默保留本地缓存
    clean = {'enabled': bool(cfg.get('enabled', True)),
             'items': [it for it in cfg.get('items')
                       if isinstance(it, dict) and it.get('text')]}
    # 内容规范化后与现有缓存一致 → 无更新，跳过写盘
    if ANNOUNCEMENT_CACHE_JSON.exists():
        try:
            with open(ANNOUNCEMENT_CACHE_JSON, 'r', encoding='utf-8') as f:
                if json.load(f) == clean:
                    return
        except Exception:
            pass  # 现有缓存损坏 → 走正常覆盖
    tmp = ANNOUNCEMENT_CACHE_JSON.with_suffix('.json.tmp')
    tmp.parent.mkdir(parents=True, exist_ok=True)
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ANNOUNCEMENT_CACHE_JSON)

def _announcement_refresher_loop():
    while True:
        _refresh_announcement_cache()
        time.sleep(_ANNOUNCEMENT_REFRESH_INTERVAL)

def _ensure_announcement_refresher():
    """懒启动后台拉取线程（仅启动一次，daemon 不阻断退出）。"""
    global _announcement_refresher_started
    if _announcement_refresher_started:
        return
    with _announcement_refresher_lock:
        if _announcement_refresher_started:
            return
        _announcement_refresher_started = True
        t = threading.Thread(target=_announcement_refresher_loop,
                             name='announcement-refresher', daemon=True)
        t.start()

def _load_announcement_file(path):
    """读取单个公告配置文件；enabled:false 返回 'disabled'，有效返回配置 dict，其余 None。"""
    try:
        if not path.exists():
            return None
        with open(path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        if not cfg.get('enabled', True):
            return 'disabled'
        return cfg if _announcement_valid(cfg) else None
    except Exception as e:
        print(f"[announcement] 读取公告配置失败（{path}，降级）: {e}")
        return None

@app.route('/api/announcement', methods=['GET'])
def api_announcement():
    """顶部公告条配置（公开只读，fail-open）。

    解析顺序：data/announcement.json（用户手动覆盖，不进 git，enabled:false
    可永久关闭）> data/announcement_cache.json（官网定时拉取的本地缓存）。
    两者都无有效内容（含首次运行且断网）一律返回空 items，前端不渲染公告条。
    """
    from modules.core.paths import ANNOUNCEMENT_JSON, ANNOUNCEMENT_CACHE_JSON
    _ensure_announcement_refresher()
    for path in (ANNOUNCEMENT_JSON, ANNOUNCEMENT_CACHE_JSON):
        cfg = _load_announcement_file(path)
        if cfg == 'disabled':
            return jsonify({'enabled': False, 'items': []})
        if isinstance(cfg, dict):
            items = [it for it in (cfg.get('items') or [])
                     if isinstance(it, dict) and it.get('text')]
            return jsonify({'enabled': True, 'items': items})
    return jsonify({'enabled': False, 'items': []})

# ─── 作者手记「也谢谢这些名字」：官网名单 + 出厂快照兜底 ───
# 解析顺序：data/donors.json（用户手动覆盖，enabled:false 可关闭）
#          > data/donors_cache.json（官网 30 分钟定时拉取的本地缓存）
#          > assets/web/donors.json（随包出厂快照，只读，断网/首次运行也能显示）
# 拉取走多域名静默通道（同公告），失败零输出，沿用缓存/快照。
_DONORS_REFRESH_INTERVAL = 30 * 60
_DONORS_FETCH_TIMEOUT = 8
_DONORS_MAX_NAMES = 500
_DONORS_MAX_NAME_LEN = 24
_donors_refresher_started = False
_donors_refresher_lock = threading.Lock()

def _clean_donor_names(raw):
    """官网名单是不可信输入：只收字符串，去控制字符、限长、限总量、去重保序。"""
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for item in raw:
        if not isinstance(item, str):
            continue
        name = ''.join(ch for ch in item.strip() if ch.isprintable()).strip()
        if not name or len(name) > _DONORS_MAX_NAME_LEN or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= _DONORS_MAX_NAMES:
            break
    return out

def _donors_remote_valid(cfg):
    """官网名单内容校验：dict 且含至少一条合法名字。"""
    return isinstance(cfg, dict) and bool(_clean_donor_names(cfg.get('names')))


def _refresh_donors_cache():
    """从官网拉取名单，成功且内容有变化才原子覆盖本地缓存。

    拉取走多域名静默通道，任何域名均失败时保留旧缓存；全程零输出，避免污染巡检日志。
    """
    from modules.core.paths import DONORS_CACHE_JSON
    from modules.config.official_json import fetch_official_json
    cfg, _ = fetch_official_json(
        '/donors.json', 'DBCheck-Donors/1.0',
        _DONORS_FETCH_TIMEOUT, _donors_remote_valid)
    if cfg is None:
        return  # 所有域名均失败：静默保留本地缓存
    clean = {'enabled': bool(cfg.get('enabled', True)),
             'names': _clean_donor_names(cfg.get('names'))}
    if DONORS_CACHE_JSON.exists():
        try:
            with open(DONORS_CACHE_JSON, 'r', encoding='utf-8') as f:
                if json.load(f) == clean:
                    return
        except Exception:
            pass  # 现有缓存损坏 → 走正常覆盖
    tmp = DONORS_CACHE_JSON.with_suffix('.json.tmp')
    tmp.parent.mkdir(parents=True, exist_ok=True)
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DONORS_CACHE_JSON)

def _donors_refresher_loop():
    while True:
        _refresh_donors_cache()
        time.sleep(_DONORS_REFRESH_INTERVAL)

def _ensure_donors_refresher():
    """懒启动后台拉取线程（仅启动一次，daemon 不阻断退出）。"""
    global _donors_refresher_started
    if _donors_refresher_started:
        return
    with _donors_refresher_lock:
        if _donors_refresher_started:
            return
        _donors_refresher_started = True
        t = threading.Thread(target=_donors_refresher_loop,
                             name='donors-refresher', daemon=True)
        t.start()

def _load_donors_file(path):
    """读取名单文件；enabled:false 返回 'disabled'，有效返回 {'names': [...]}，其余 None。"""
    try:
        if not path.exists():
            return None
        with open(path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict) or not cfg.get('enabled', True):
            return 'disabled'
        names = _clean_donor_names(cfg.get('names'))
        return {'names': names} if names else None
    except Exception as e:
        print(f"[donors] 读取名单失败（{path}，降级）: {e}")
        return None

@app.route('/api/donors', methods=['GET'])
def api_donors():
    """作者手记名字墙（公开只读）：手动覆盖 > 官网缓存 > 出厂快照；只返回名字。"""
    from modules.core.paths import DONORS_JSON, DONORS_CACHE_JSON, ASSETS_DIR
    _ensure_donors_refresher()
    for path, source in ((DONORS_JSON, 'override'), (DONORS_CACHE_JSON, 'cache')):
        cfg = _load_donors_file(path)
        if cfg == 'disabled':
            return jsonify({'enabled': False, 'names': [], 'source': source})
        if isinstance(cfg, dict):
            return jsonify({'enabled': True, 'names': cfg['names'], 'source': source})
    bundled = ASSETS_DIR / 'web' / 'donors.json'
    cfg = _load_donors_file(bundled)
    if isinstance(cfg, dict):
        return jsonify({'enabled': True, 'names': cfg['names'], 'source': 'bundled'})
    return jsonify({'enabled': False, 'names': [], 'source': 'none'})

# ─── 贡献者徽章墙：随包快照只读，与捐赠名单物理分区 ───
# 名单更新频率极低（代码/issue 贡献），随版本发版更新即可，不做运行时远端拉取。
# 只返回合法 GitHub 登录名与本地拼装的主页；不采信文件里的任意 url，防跳转钓鱼。
_CONTRIB_LOGIN_RE = re.compile(r'^[A-Za-z0-9_.-]{1,39}$')

@app.route('/api/contributors', methods=['GET'])
def api_contributors():
    try:
        from modules.core.paths import ASSETS_DIR
        path = ASSETS_DIR / 'web' / 'contributors.json'
        if not path.exists():
            return jsonify({'enabled': False, 'names': [], 'source': 'none'})
        with open(path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict) or not cfg.get('enabled', True):
            return jsonify({'enabled': False, 'names': [], 'source': 'bundled'})
        names = []
        seen = set()
        for item in (cfg.get('names') or []):
            if not isinstance(item, dict):
                continue
            login = str(item.get('login', '')).strip()
            if not _CONTRIB_LOGIN_RE.match(login) or login in seen:
                continue
            seen.add(login)
            kind = 'code' if item.get('kind') == 'code' else 'issue'
            entry = {'login': login, 'url': 'https://github.com/' + login, 'kind': kind}
            if item.get('is_author') is True:
                entry['is_author'] = True
            # 展示名与 GitHub 登录名分离：作者显示 Jack Ge，链接/头像仍用真实登录名
            display_name = str(item.get('display_name', '')).strip()
            if display_name:
                entry['display_name'] = display_name[:60]
            names.append(entry)
        return jsonify({'enabled': bool(names), 'names': names,
                        'code_count': sum(1 for n in names if n['kind'] == 'code'),
                        'issue_count': sum(1 for n in names if n['kind'] == 'issue'),
                        'source': 'bundled'})
    except Exception as e:
        print(f"[contributors] 读取名单失败（降级）: {e}")
        return jsonify({'enabled': False, 'names': [], 'source': 'none'})

@app.route('/api/config', methods=['GET'])
def api_get_config():
    cfg_path = paths.DBC_CONFIG_PATH
    if not os.path.exists(cfg_path):
        return jsonify({})
    with open(cfg_path, 'r', encoding='utf-8') as f:
        cfg = json.load(f)
    return jsonify({
        'oracle_client_lib_dir': cfg.get('oracle_client_lib_dir', ''),
        'yashandb_driver_lib_dir': cfg.get('yashandb_driver_lib_dir', ''),
        'language': cfg.get('language', 'zh'),
        'notification': cfg.get('notification', {'enabled': False}),
        'show_ai_assistant': cfg.get('show_ai_assistant', True)
    })

@app.route('/api/config', methods=['POST'])
def api_save_config():
    data = request.json or {}
    cfg_path = paths.DBC_CONFIG_PATH
    existing = {}
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            existing = json.load(f)
    if 'oracle_client_lib_dir' in data:
        existing['oracle_client_lib_dir'] = data['oracle_client_lib_dir']
    if 'yashandb_driver_lib_dir' in data:
        existing['yashandb_driver_lib_dir'] = data['yashandb_driver_lib_dir']
    if 'notification' in data:
        existing['notification'] = data['notification']
    if 'show_ai_assistant' in data:
        existing['show_ai_assistant'] = bool(data['show_ai_assistant'])
    with open(cfg_path, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=4)
    return jsonify({'ok': True})

# ─── 反向代理子路径：平台内配置 + Nginx 示例 ───────────────────────────
# 示例内嵌为常量而非读 docs/nginx/*.conf：PyInstaller spec 不含 docs 目录，
# 打包版读文件会丢内容。'/raccoonx' 为占位，返回时按当前配置值整体替换。
_NGINX_SUBPATH_TEMPLATE = """# RaccoonX 反向代理子路径配置示例（前缀 /raccoonx）
# 平台内已配置 context_path=/raccoonx，无需设置任何环境变量，保存后即时生效。
# 关键：X-Forwarded-Prefix 必须与平台内配置的前缀一致，后端据此启用子路径模式；
#       直连 5003 不带该头，仍按根路径访问，两者互不影响。
server {
    listen 443 ssl http2;
    server_name your.domain;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    client_max_body_size 100m;

    location = /raccoonx { return 301 /raccoonx/; }

    # 尾斜杠剥掉 /raccoonx 前缀，后端仍按 /api/...、/static/... 收到请求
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

    # Socket.IO 必须单独 location + Upgrade 头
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
"""

from modules.user_management.utils.auth_decorator import (
    login_required as _ctx_login_required, require_admin as _ctx_require_admin,
    require_permission as _ctx_require_permission,
)


def _context_path_payload():
    env_raw = (os.environ.get('DBCHECK_CONTEXT_PATH')
               or os.environ.get('APPLICATION_ROOT')
               or os.environ.get('SCRIPT_NAME') or '').strip()
    cfg_ctx = _platform_context_path()
    sample = cfg_ctx or '/raccoonx'
    return {
        'ok': True,
        'configured': cfg_ctx,
        'env_override': bool(env_raw),
        'env_path': _normalize_context_path(env_raw),
        'active': _resolve_context_path(),
        'header': _forwarded_prefix(),
        'mode': 'env' if env_raw else ('header-match' if cfg_ctx else 'off'),
        'nginx_conf': _NGINX_SUBPATH_TEMPLATE.replace('/raccoonx', sample),
    }


@app.route('/api/context-path', methods=['GET'])
@_ctx_login_required
def api_get_context_path():
    """平台内子路径配置状态 + 与当前前缀匹配的 Nginx 示例。"""
    return jsonify(_context_path_payload())


@app.route('/api/context-path', methods=['POST'])
@_ctx_require_admin
def api_save_context_path():
    """保存/清除平台内 context_path。

    按 X-Forwarded-Prefix 头匹配生效，保存后无需重启；直连请求不受影响。
    写 dbc_config.json 采用临时文件 + os.replace 原子替换，避免半截 JSON。
    """
    data = request.get_json(silent=True) or {}
    raw = data.get('context_path', '')
    if not isinstance(raw, str):
        return jsonify({'ok': False, 'error': 'context_path must be a string'}), 400
    normalized = _normalize_context_path(raw)
    if raw.strip() and raw.strip() != '/' and not normalized:
        return jsonify({'ok': False, 'error': '非法前缀：只允许字母、数字及 / - . _ ~，且不得含 ..'}), 400
    cfg_path = paths.DBC_CONFIG_PATH
    try:
        existing = {}
        if os.path.exists(cfg_path):
            with open(cfg_path, 'r', encoding='utf-8-sig') as f:
                existing = json.load(f)
        if normalized:
            existing['context_path'] = normalized
        else:
            existing.pop('context_path', None)
        tmp = str(cfg_path) + '.ctx.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=4)
        os.replace(tmp, cfg_path)
        _CTX_CFG_CACHE['key'] = None
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]}), 500
    return jsonify(_context_path_payload())

# ─── 插件市场镜像配置 API ─────────────────────────────

@app.route('/api/plugin_market/registry_urls', methods=['GET'])
def api_get_plugin_market_registry_urls():
    """获取当前插件市场 registry URLs"""
    try:
        from modules.pluginkit.market import get_market, DEFAULT_REGISTRY_URLS
        market = get_market()
        urls = market.get_registry_urls()
        return jsonify({'ok': True, 'urls': urls, 'defaults': DEFAULT_REGISTRY_URLS})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/plugin_market/registry_urls', methods=['POST'])
def api_save_plugin_market_registry_urls():
    """保存用户自定义插件市场 registry URLs"""
    data = request.json or {}
    urls = data.get('urls', [])
    if not isinstance(urls, list) or len(urls) == 0:
        return jsonify({'ok': False, 'error': 'urls 必须是非空列表'}), 400
    try:
        from modules.pluginkit.market import get_market
        market = get_market()
        ok = market.set_registry_urls(urls)
        if ok:
            return jsonify({'ok': True, 'msg': '插件市场镜像地址已保存'})
        else:
            return jsonify({'ok': False, 'error': '保存失败'}), 500
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/plugin_market/registry_urls/reset', methods=['POST'])
def api_reset_plugin_market_registry_urls():
    """重置为默认镜像地址"""
    try:
        from modules.pluginkit.market import get_market, DEFAULT_REGISTRY_URLS
        market = get_market()
        market.set_registry_urls(DEFAULT_REGISTRY_URLS)
        return jsonify({'ok': True, 'msg': '已重置为默认镜像地址', 'urls': DEFAULT_REGISTRY_URLS})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/plugin_market/save_builtin_registry', methods=['POST'])
def api_save_builtin_registry():
    """保存当前市场数据到内置 registry.json（离线兜底）"""
    try:
        from modules.pluginkit.market import get_market
        market = get_market()
        result = market.save_builtin_registry()
        return jsonify(result)
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


# ─── Oracle Client 下载 & 状态 API ─────────────────────────────
def _get_oracle_platform_key():
    """根据系统返回 oracle_client 子目录名"""
    import platform as _pl
    sys_name = _pl.system().lower()
    arch = _pl.machine().lower()
    if sys_name == 'windows':
        return 'windows_x64'
    elif sys_name == 'linux':
        return 'linux_x64'
    elif sys_name == 'darwin':
        return 'darwin_arm64' if arch in ('arm64', 'aarch64') else 'darwin_x64'
    return 'windows_x64'  # fallback


# Oracle Instant Client 下载进度（全局，供 download 和 status 接口共享）
_oracle_client_download_progress = {'progress': 0, 'status': 'idle', 'message': '', 'error': None}

# 所有驱动下载进度（全局）
_all_drivers_download_progress = {'progress': 0, 'status': 'idle', 'message': '', 'error': None}


def _check_oracle_client_installed(platform_key=None):
    """检查 Oracle Instant Client 是否已安装，返回 dict"""
    import sys
    if platform_key is None:
        platform_key = _get_oracle_platform_key()
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = BASE_DIR
    install_dir = os.path.join(base_dir, 'drivers', 'oracle_client', platform_key)

    # 检测标记文件（基本库 + 核心运行时）
    if platform_key == 'windows_x64':
        marker = os.path.join(install_dir, 'oci.dll')
        core_marker = os.path.join(install_dir, 'oraociei.dll')
    elif platform_key == 'linux_x64':
        marker = os.path.join(install_dir, 'libclntsh.so')
        core_marker = os.path.join(install_dir, 'libociei.so')
    else:
        marker = os.path.join(install_dir, 'libclntsh.dylib')
        core_marker = os.path.join(install_dir, 'libociei.dylib')

    installed = os.path.exists(marker) and os.path.exists(core_marker)
    version = 'unknown'
    missing_core = os.path.exists(marker) and not os.path.exists(core_marker)

    # 尝试从文件内容中检测版本
    if installed:
        readme = os.path.join(install_dir, 'README.md')
        if os.path.exists(readme):
            try:
                import re
                with open(readme, 'r', encoding='utf-8', errors='ignore') as _f:
                    content = _f.read()
                    m = re.search(r'(\d+\.\d+)', content)
                    if m:
                        version = m.group(1)
            except Exception:
                pass

    return {
        'installed': installed,
        'missing_core': missing_core,
        'platform': platform_key,
        'version': version,
        'install_dir': install_dir
    }


@app.route('/api/oracle_client_status', methods=['GET'])
def api_oracle_client_status():
    """获取 Oracle Instant Client 安装状态"""
    platform_key = request.args.get('platform') or None
    result = _check_oracle_client_installed(platform_key)
    return jsonify(result)


@app.route('/api/yashandb_driver_status', methods=['GET'])
def api_yashandb_driver_status():
    """获取 YashanDB 驱动安装状态"""
    try:
        import modules.ingest.drivers as download_drivers
        import importlib
        importlib.reload(download_drivers)
        result = download_drivers.check_all_drivers()
        yashandb = result.get('yashandb', {})
        return jsonify({
            'installed': yashandb.get('installed', False),
            'platform': yashandb.get('platform', ''),
            'install_dir': yashandb.get('install_dir', ''),
            'version': 'unknown'
        })
    except Exception as e:
        return jsonify({'installed': False, 'platform': '', 'install_dir': '', 'version': 'unknown', 'error': str(e)})


@app.route('/api/sqlserver_odbc_status', methods=['GET'])
def api_sqlserver_odbc_status():
    """获取 SQL Server ODBC 驱动安装状态，检测系统架构并提示安装"""
    try:
        import pyodbc
        installed = [d for d in pyodbc.drivers() if d.strip()]
        preferred = ['ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server',
                     'ODBC Driver 13 for SQL Server', 'SQL Server']
        best = None
        for d in preferred:
            if d in installed:
                best = d
                break

        # 检测系统架构
        import platform, sys, os
        machine = platform.machine().lower()
        if machine in ('amd64', 'x86_64'):
            sys_arch = 'x64'
            msi_name = 'msodbcsql_x64.msi'
        elif machine in ('x86', 'i386', 'i686'):
            sys_arch = 'x86'
            msi_name = 'msodbcsql_x86.msi'
        elif machine in ('arm64', 'aarch64'):
            sys_arch = 'arm64'
            msi_name = 'msodbcsql_arm64.msi'
        else:
            sys_arch = machine
            msi_name = None

        # 检查本地 drivers/sqlserver/ 下是否有对应的 MSI
        # 路径逻辑：PyInstaller 打包后用 exe 所在目录，开发模式下用 __file__ 所在目录
        local_msi_path = None
        if msi_name:
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = BASE_DIR
            msi_path = os.path.join(base_dir, 'drivers', 'sqlserver', msi_name)
            if os.path.isfile(msi_path):
                local_msi_path = msi_path

        download_url = 'https://learn.microsoft.com/zh-cn/sql/connect/odbc/download-odbc-driver-for-sql-server'

        return jsonify({
            'ok': True,
            'available': installed,
            'using': best or (installed[0] if installed else ''),
            'best_driver': best,
            'system_arch': sys_arch,
            'msi_name': msi_name,
            'local_msi_available': local_msi_path is not None,
            'local_msi_path': local_msi_path,
            'download_url': download_url
        })
    except Exception as e:
        return jsonify({'ok': False, 'available': [], 'using': '', 'best_driver': None, 'error': str(e)})


@app.route('/api/driver_status', methods=['GET'])
def api_driver_status():
    """获取所有数据库客户端驱动的安装状态（合并）"""
    import sys, os, platform
    result = {
        'oracle': {'ok': False, 'installed': False},
        'yashandb': {'ok': False, 'installed': False},
        'odbc': {'ok': False, 'installed': False}
    }
    # 1. Oracle Instant Client
    try:
        platform_key = request.args.get('platform') or None
        oracle_status = _check_oracle_client_installed(platform_key)
        result['oracle'] = {'ok': True}
        result['oracle'].update(oracle_status)
    except Exception as e:
        result['oracle']['error'] = str(e)
    # 2. YashanDB Driver
    try:
        import modules.ingest.drivers as download_drivers
        import importlib
        importlib.reload(download_drivers)
        dr = download_drivers.check_all_drivers()
        y = dr.get('yashandb', {})
        result['yashandb'] = {
            'ok': True,
            'installed': y.get('installed', False),
            'platform': y.get('platform', ''),
            'install_dir': y.get('install_dir', '')
        }
    except Exception as e:
        result['yashandb']['error'] = str(e)
    # 3. SQL Server ODBC Driver
    try:
        import pyodbc
        installed = [d for d in pyodbc.drivers() if d.strip()]
        preferred = ['ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server',
                     'ODBC Driver 13 for SQL Server', 'SQL Server']
        best = next((d for d in preferred if d in installed), None)
        machine = platform.machine().lower()
        if machine in ('amd64', 'x86_64'):
            sys_arch, msi_name = 'x64', 'msodbcsql_x64.msi'
        elif machine in ('x86', 'i386', 'i686'):
            sys_arch, msi_name = 'x86', 'msodbcsql_x86.msi'
        elif machine in ('arm64', 'aarch64'):
            sys_arch, msi_name = 'arm64', 'msodbcsql_arm64.msi'
        else:
            sys_arch, msi_name = machine, None
        local_msi_path = None
        if msi_name:
            base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else BASE_DIR
            msi_path = os.path.join(base_dir, 'drivers', 'sqlserver', msi_name)
            if os.path.isfile(msi_path):
                local_msi_path = msi_path
        result['odbc'] = {
            'ok': True,
            'installed': len(installed) > 0,
            'available': installed,
            'using': best or (installed[0] if installed else ''),
            'best_driver': best,
            'system_arch': sys_arch,
            'msi_name': msi_name,
            'local_msi_available': local_msi_path is not None,
            'local_msi_path': local_msi_path,
            'download_url': 'https://learn.microsoft.com/zh-cn/sql/connect/odbc/download-odbc-driver-for-sql-server'
        }
    except Exception as e:
        result['odbc']['error'] = str(e)
    return jsonify(result)


@app.route('/api/oracle_client_download', methods=['POST'])
def api_oracle_client_download():
    """
    触发 Oracle Instant Client 自动下载
    返回下载状态，前端通过轮询 oracle_client_status 获取完成状态
    """
    data = request.json or {}
    platform_key = data.get('platform') or None

    # 检查是否已安装
    status = _check_oracle_client_installed(platform_key)
    if status['installed']:
        return jsonify({'ok': True, 'already_installed': True, 'message': f"Oracle Instant Client {status['version']} 已安装", **status})

    import threading, json as _json, sys

    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = BASE_DIR

    # 重置全局下载状态
    _oracle_client_download_progress.update({'progress': 0, 'status': 'downloading', 'message': '正在启动下载...', 'error': None})

    def _do_download():
        try:
            sys_path_added = False
            script_dir = BASE_DIR
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
                sys_path_added = True

            # 强制重新加载模块，确保使用最新代码（避免 Python 模块缓存）
            import importlib
            import modules.ingest.oracle_client as download_oracle_client
            importlib.reload(download_oracle_client)
            download_instant_client = download_oracle_client.download_instant_client

            def on_progress(status_str, progress, total, msg):
                _oracle_client_download_progress['status'] = status_str
                _oracle_client_download_progress['progress'] = progress
                _oracle_client_download_progress['message'] = msg

            result = download_instant_client(
                platform_key=platform_key,
                target_dir=base_dir,
                progress_callback=on_progress
            )

            if result['success']:
                _oracle_client_download_progress['status'] = 'done'
                _oracle_client_download_progress['progress'] = 100
                _oracle_client_download_progress['message'] = f"Oracle Instant Client {result['version']} 安装成功"
            else:
                _oracle_client_download_progress['status'] = 'error'
                _oracle_client_download_progress['error'] = result.get('error', '未知错误')
                _oracle_client_download_progress['message'] = result.get('error', '下载失败')

        except Exception as e:
            _oracle_client_download_progress['status'] = 'error'
            _oracle_client_download_progress['error'] = str(e)
            _oracle_client_download_progress['message'] = f'下载异常: {e}'
        finally:
            if sys_path_added and script_dir in sys.path:
                sys.path.remove(script_dir)

    # 在后台线程中下载
    t = threading.Thread(target=_do_download, daemon=True)
    t.start()

    return jsonify({'ok': True, 'message': '下载已启动', 'platform': platform_key or _get_oracle_platform_key()})


@app.route('/api/oracle_client_download_status', methods=['GET'])
def api_oracle_client_download_status():
    """获取下载进度（配合 SSE 或轮询使用）"""
    # 检查安装状态
    status = _check_oracle_client_installed()
    # 返回真实下载进度（来自全局变量）
    progress = _oracle_client_download_progress.copy()
    return jsonify({
        'installed': status['installed'],
        'version': status['version'],
        'platform': status['platform'],
        'download_progress': progress['progress'],
        'download_status': progress['status'],
        'download_message': progress['message'],
        'download_error': progress['error'],
    })


@app.route('/api/download_all_drivers', methods=['POST'])
def api_download_all_drivers():
    """
    一键下载所有驱动：
    1. 下载 drivers.zip（通用驱动）
    2. 下载对应平台的 Oracle Instant Client
    """
    import threading, sys

    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = BASE_DIR

    # 重置全局下载状态
    global _all_drivers_download_progress
    _all_drivers_download_progress = {
        'progress': 0,
        'status': 'downloading',
        'message': '正在准备下载...',
        'error': None
    }

    def _do_download_all():
        try:
            import importlib
            import modules.ingest.drivers as download_drivers
            import modules.ingest.oracle_client as download_oracle_client

            # 强制重新加载模块
            importlib.reload(download_drivers)
            importlib.reload(download_oracle_client)

            # 步骤1：下载 drivers.zip
            _all_drivers_download_progress['message'] = '正在下载通用驱动包（drivers.zip）...'
            _all_drivers_download_progress['progress'] = 10

            def on_drivers_progress(status_str, progress, total, msg):
                _all_drivers_download_progress['message'] = f'通用驱动：{msg}'
                _all_drivers_download_progress['progress'] = int(progress * 0.5)  # 前 50%

            result_drivers = download_drivers.download_drivers(
                target_dir=base_dir,
                progress_callback=on_drivers_progress
            )

            if not result_drivers['success']:
                _all_drivers_download_progress['status'] = 'error'
                _all_drivers_download_progress['error'] = result_drivers.get('error', '下载通用驱动失败')
                _all_drivers_download_progress['message'] = f"通用驱动下载失败：{result_drivers.get('error')}"
                return

            _all_drivers_download_progress['progress'] = 50
            _all_drivers_download_progress['message'] = '通用驱动下载完成，正在下载 Oracle Instant Client...'

            # 步骤2：下载 Oracle Instant Client
            def on_oracle_progress(status_str, progress, total, msg):
                _all_drivers_download_progress['message'] = f'Oracle Client：{msg}'
                _all_drivers_download_progress['progress'] = 50 + int(progress * 0.5)  # 后 50%

            result_oracle = download_oracle_client.download_instant_client(
                target_dir=base_dir,
                progress_callback=on_oracle_progress
            )

            if not result_oracle['success'] and not result_oracle.get('error', '').startswith('已安装'):
                _all_drivers_download_progress['status'] = 'error'
                _all_drivers_download_progress['error'] = result_oracle.get('error', '下载 Oracle Client 失败')
                _all_drivers_download_progress['message'] = f"Oracle Client 下载失败：{result_oracle.get('error')}"
                return

            # 完成
            _all_drivers_download_progress['status'] = 'done'
            _all_drivers_download_progress['progress'] = 100
            _all_drivers_download_progress['message'] = '[OK] 所有驱动下载并安装成功！'

        except Exception as e:
            _all_drivers_download_progress['status'] = 'error'
            _all_drivers_download_progress['error'] = str(e)
            _all_drivers_download_progress['message'] = f'下载异常：{e}'

    # 在后台线程中下载
    t = threading.Thread(target=_do_download_all, daemon=True)
    t.start()

    return jsonify({'ok': True, 'message': '开始下载所有驱动...'})


@app.route('/api/download_all_drivers_status', methods=['GET'])
def api_download_all_drivers_status():
    """获取所有驱动下载进度"""
    progress = _all_drivers_download_progress.copy()
    return jsonify({
        'download_progress': progress['progress'],
        'download_status': progress['status'],
        'download_message': progress['message'],
        'download_error': progress['error'],
    })


@app.route('/api/test_db', methods=['POST'])
def api_test_db():
    data = request.json
    db_type = data.get('db_type', 'mysql')
    # 统一连接测试分发：注册表 -> 插件 connect_test 复用 -> 兜底
    # 经线程隔离 + 硬超时包装，避免 C 层驱动在 gevent 下钉死 hub 致前端 Failed to fetch
    return jsonify(_conn_test_with_timeout(db_type, data, 'regular'))


# ---------------------------------------------------------------------------
# 本地 Ollama 访问的健壮性辅助（与 modules/inspection/analyzer.py 保持一致）
# 规避：系统 HTTP 代理拦截本机 LAN IP → 404；Windows 本机 LAN IP 自连 loopback 被拒。
# ---------------------------------------------------------------------------
_OLLAMA_LOCAL_HOSTS = None


def _ollama_is_local_host(host):
    global _OLLAMA_LOCAL_HOSTS
    h = (host or '').lower().strip()
    if h in ('localhost', '127.0.0.1', '::1', '[::1]', '0.0.0.0') or h.startswith('127.'):
        return True
    if _OLLAMA_LOCAL_HOSTS is None:
        s = {'localhost', '127.0.0.1', '::1', '[::1]', '0.0.0.0'}
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None):
                s.add(info[4][0])
        except Exception:
            pass
        try:
            _sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            _sk.connect(('8.8.8.8', 80))
            s.add(_sk.getsockname()[0])
            _sk.close()
        except Exception:
            pass
        _OLLAMA_LOCAL_HOSTS = s
    return h in _OLLAMA_LOCAL_HOSTS


def _ollama_normalize_url(api_url):
    """本机 Ollama 地址归一化为 127.0.0.1（远程地址保持原样）"""
    if not api_url:
        return api_url
    m = re.match(r'^(https?://)([^/:]+)(.*)$', api_url.strip())
    if not m:
        return api_url
    scheme, host, rest = m.group(1), m.group(2), m.group(3)
    if _ollama_is_local_host(host):
        return scheme + '127.0.0.1' + rest
    return api_url


def _ollama_no_proxy_opener():
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


@app.route('/api/test_ollama', methods=['POST'])
def api_test_ollama():
    """测试 Ollama 连接"""
    import urllib.request, json as _json
    data = request.json or {}
    api_url = (data.get('api_url') or 'http://localhost:11434').rstrip('/')
    model   = data.get('model') or 'qwen2.5:7b'

    # 本机地址归一化为 127.0.0.1，并绕过系统代理直连
    api_url = _ollama_normalize_url(api_url)
    opener = _ollama_no_proxy_opener()

    # 先测 /api/tags（列出模型）
    tags_url = api_url + '/api/tags'
    try:
        req = urllib.request.Request(tags_url, headers={'Content-Type': 'application/json'})
        with opener.open(req, timeout=10) as resp:
            body = resp.read().decode('utf-8')
            try:
                result = _json.loads(body)
                models = result.get('models', [])
                model_names = [m.get('name', '') for m in models]
                if model_names:
                    return jsonify({'ok': True, 'msg': _t('webui.ollama_models_found').format(models=', '.join(model_names))})
                return jsonify({'ok': True, 'msg': _t('webui.ollama_no_models')})
            except _json.JSONDecodeError:
                return jsonify({'ok': False, 'msg': _t('webui.err_data_format').format(body=body[:200])})
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='replace')[:200]
        return jsonify({'ok': False, 'msg': f'HTTP {e.code}: {body}'})
    except Exception as e:
        return jsonify({'ok': False, 'msg': _t('webui.err_conn_failed').format(e=e)})


def _probe_openai_model(api_url, api_key, model):
    """退化探测：用用户填写的 model 向 /chat/completions 发一次最小请求，
    验证该模型是否真实可用（用于 /models 端点不可用或返回空时）。"""
    import urllib.request, json as _json
    chat_url = api_url + '/chat/completions'
    payload = _json.dumps({
        'model': model,
        'messages': [{'role': 'user', 'content': 'hi'}],
        'max_tokens': 1,
        'stream': False,
    }).encode('utf-8')
    req = urllib.request.Request(chat_url, data=payload, headers={
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {api_key}'
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode('utf-8', errors='ignore')
            try:
                result = _json.loads(body)
            except _json.JSONDecodeError:
                result = {}
            if isinstance(result, dict) and result.get('choices'):
                return jsonify({'ok': True, 'msg': _t('webui.ai_test_ok')})
            return jsonify({'ok': False, 'msg': (_t('webui.ai_test_fail') or '测试失败') + ': 模型 "%s" 未返回有效响应' % model})
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8', errors='replace')[:300]
        err_lower = err_body.lower()
        # 模型不存在类错误：404/400 + 响应体含 model not found / does not exist 等
        is_model_err = (e.code in (404, 400)) and (
            'model' in err_lower and ('not found' in err_lower or 'does not exist' in err_lower or '无此模型' in err_lower)
        )
        if is_model_err:
            return jsonify({'ok': False, 'msg': '模型 "%s" 不可用或不存在: %s' % (model, err_body[:150])})
        return jsonify({'ok': False, 'msg': 'HTTP %d: %s' % (e.code, err_body)})
    except Exception as e:
        return jsonify({'ok': False, 'msg': _t('webui.err_conn_failed').format(e=e)})


@app.route('/api/test_openai', methods=['POST'])
def api_test_openai():
    """测试 OpenAI / 兼容 API 连接（OpenAI、DeepSeek、Azure 等），
    并校验用户填写的 model 是否真实存在于可用模型中。"""
    import urllib.request, json as _json
    data = request.json or {}
    api_url = (data.get('api_url') or 'https://api.openai.com/v1').rstrip('/')
    api_key = data.get('api_key', '')
    model = data.get('model') or 'gpt-4o-mini'

    if not api_key:
        return jsonify({'ok': False, 'msg': _t('webui.ai_err_no_key')})

    # 先用 /models 端点验证 API Key 是否有效，并校验用户填写的 model
    test_url = api_url + '/models'
    try:
        req = urllib.request.Request(test_url, headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}'
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode('utf-8')
            try:
                result = _json.loads(body)
                models = result.get('data', [])
                if isinstance(models, list) and len(models) > 0:
                    model_ids = [m.get('id', '') for m in models]
                    if model in model_ids:
                        return jsonify({'ok': True, 'msg': _t('webui.ai_test_ok') + '，可用模型: ' + ', '.join(model_ids[:5])})
                    # 模型不在可用列表中 → 明确失败，不再误报"连接成功"
                    return jsonify({'ok': False, 'msg': '模型名称 "%s" 不在可用模型列表中，可用模型示例: %s' % (model, ', '.join(model_ids[:5]))})
                # /models 返回空列表，退化到真实 chat 探测
                return _probe_openai_model(api_url, api_key, model)
            except _json.JSONDecodeError:
                # /models 返回非标准格式，退化到真实 chat 探测
                return _probe_openai_model(api_url, api_key, model)
    except urllib.error.HTTPError as e:
        # /models 调用失败（如某些兼容网关无此端点），退化到真实 chat 探测
        return _probe_openai_model(api_url, api_key, model)
    except Exception as e:
        return jsonify({'ok': False, 'msg': _t('webui.err_conn_failed').format(e=e)})


@app.route('/api/test_ssh', methods=['POST'])
def api_test_ssh():
    """测试 SSH 连接"""
    data = request.json
    ok, msg = test_ssh_connection(
        data.get('ssh_host', ''),
        data.get('ssh_port', 22),
        data.get('ssh_user', 'root'),
        data.get('ssh_password') or None,
        data.get('ssh_key_file') or None,
        data.get('ssh_key_password') or None
    )
    return jsonify({'ok': ok, 'msg': msg})


@app.route('/plugin-logo/<db_type>')
def plugin_logo(db_type):
    """从插件目录读取 logo.png（前端 db_type 下拉图标）。404 时前端回退 emoji。"""
    try:
        from modules.pluginkit.loader import discover_plugins
        for p in discover_plugins():
            if p.get('enabled') and p.get('db_type') == db_type:
                logo = os.path.join(p.get('path') or '', 'logo.png')
                if os.path.exists(logo):
                    return send_file(logo, mimetype='image/png')
                break
    except Exception:
        pass
    return '', 404


@app.route('/db_logos/<filename>')
def db_logo_file(filename):
    """首页库标雨：从 assets/db_logos 提供真实数据库图标，文件名白名单防目录穿越。"""
    safe = os.path.basename(str(filename))
    if not re.fullmatch(r'[A-Za-z0-9_-]+\.(png|jpg|jpeg)', safe):
        return '', 404
    fp = os.path.join(str(PROJECT_ROOT), 'assets', 'db_logos', safe)
    if not os.path.isfile(fp):
        return '', 404
    return send_file(fp)


@app.route('/api/start_inspection', methods=['POST'])
def api_start_inspection():
    try:
        data = request.json
        db_type = data.get('db_type', 'mysql')
        inspector_name = data.get('inspector_name', data.get('inspector', 'Jack'))

        # 章节可选：读取前端勾选的章节 ID 列表
        # None/不传 -> 全量巡检（等价旧行为）；[] -> 非法（必须至少选一个章节）；[int,...] -> 仅选中章
        chapter_ids = data.get('chapter_ids', None)
        if isinstance(chapter_ids, list) and len(chapter_ids) == 0:
            return jsonify({'code': 1, 'message': '请至少选择一个章节'}), 400

        # 支持通过数据源ID获取连接信息
        datasource_id = data.get('datasource_id')
        if datasource_id:
            from modules.pro import get_instance_manager
            im = get_instance_manager()
            instance = im.get_instance_decrypted(datasource_id)
            if not instance:
                return jsonify({'ok': False, 'msg': '数据源不存在'})
            # 使用数据源的连接信息
            _meta = get_db_meta(db_type)
            _default_db = _meta.default_database if _meta else 'postgres'
            db_info = {
                'ip':        instance.get('host', ''),
                'port':      int(instance.get('port', 0) or 0),
                'user':      instance.get('user', ''),
                'tenant':    instance.get('tenant', '') or '',
                'password':  instance.get('password', ''),
                'database':  instance.get('database') or _default_db,
                'service_name': instance.get('service_name', None),
                'sysdba':    bool(instance.get('sysdba', False)),  # ← 新增（确保是布尔值）
                'name':      instance.get('name', ''),
                'desensitize': bool(data.get('desensitize', False)),
            }
            # 修复：缺省库名为空串的类型（MySQL 家族 / redis 等）若库名被旧 bug 误写为
            # 'postgres'（PG 默认残留），归零为空，连系统时回退到 'mysql'
            if _meta and _meta.default_database == '' and db_info.get('database') == 'postgres':
                db_info['database'] = ''
            # MongoDB 专用参数从数据源实例透传
            if db_type == 'mongodb':
                for _mk in ('connect_mode', 'auth_source', 'auth_mechanism', 'replica_set',
                            'tls', 'tls_ca_file', 'tls_cert_key_file', 'tls_allow_invalid_certs'):
                    if instance.get(_mk) is not None:
                        db_info[_mk] = instance[_mk]
            # Redis / Redis Cluster 专用参数透传
            if db_type in ('redis', 'redis-cluster'):
                db_info['seed_nodes'] = instance.get('seed_nodes', '')
            # SQL Server (JDBC) 双轨驱动参数透传
            if db_type == 'sqlserver_jdbc':
                for _mk in ('connection_mode', 'jdbc_url', 'instance_name',
                            'encrypt', 'trust_server_certificate'):
                    if instance.get(_mk) is not None:
                        db_info[_mk] = instance[_mk]
                # 旧实例可能没有 connection_mode 字段：sqlserver_jdbc 类型缺省走 jdbc
                if db_info.get('connection_mode') is None:
                    db_info['connection_mode'] = 'jdbc'
            # JDBC 驱动管理：从数据源实例透传 驱动版本(driver_version) 与 Oracle SID 模式(use_sid)
            # （判定用单一注册源 JDBC_PLUGIN_TO_CATALOG，覆盖 6 插件 + 核心内置 dm/gbase）
            if db_type in JDBC_PLUGIN_TO_CATALOG:
                if instance.get('driver_version') is not None:
                    db_info['driver_version'] = instance.get('driver_version')
                if db_type == 'oracle_jdbc':
                    db_info['use_sid'] = bool(instance.get('use_sid', False))
            # SSH 字段从保存的数据源实例透传（含 ssh_tunnel 隧道开关，issue #64）。
            # 必须与手动输入分支、run_inspection_task 的 ssh_info 提取保持一致，
            # 否则开启隧道开关后实际巡检仍直连数据库（不建隧道）。
            if instance.get('ssh_host'):
                db_info.update({
                    'ssh_host':         instance.get('ssh_host', ''),
                    'ssh_port':         int(instance.get('ssh_port', 22)),
                    'ssh_user':         instance.get('ssh_user', 'root'),
                    'ssh_password':     instance.get('ssh_password', ''),
                    'ssh_key_file':     instance.get('ssh_key_file', ''),
                    'ssh_key_password': instance.get('ssh_key_password', ''),
                    'ssh_ebpf':         instance.get('ssh_ebpf', True),
                    'ssh_tunnel':       bool(instance.get('ssh_tunnel', False)),
                })
        else:
            # 原有逻辑：使用手动输入的连接信息
            _meta = get_db_meta(db_type)
            _default_db = _meta.default_database if _meta else 'postgres'
            db_info = {
                'ip':        data.get('host', ''),
                'port':      int(data.get('port', 0) or 0),
                'user':      data.get('user', ''),
                'tenant':    data.get('tenant', '') or '',
                'password':  data.get('password', ''),
                'database':  data.get('database') or _default_db,
                'service_name': data.get('service_name', None),
                'sysdba':    bool(data.get('sysdba', False)),  # ← 新增（确保是布尔值）
                'sid':       data.get('sid', None),
                'output_dir': data.get('output_dir', None),
                'zip':       data.get('zip', False),
                'name':      data.get('name', ''),
                'desensitize': bool(data.get('desensitize', False)),
            }
            # 修复：缺省库名为空串的类型（MySQL 家族 / redis 等）若库名被旧 bug 误写为
            # 'postgres'（PG 默认残留），归零为空，连系统时回退到 'mysql'
            if _meta and _meta.default_database == '' and db_info.get('database') == 'postgres':
                db_info['database'] = ''
            # MongoDB 专用参数透传（通过 db_info → ssh_info 传递给插件 getData）
            if db_type == 'mongodb':
                db_info['connect_mode'] = data.get('connect_mode', 'standard')
                db_info['auth_source'] = data.get('auth_source', 'admin')
                db_info['auth_mechanism'] = data.get('auth_mechanism', '')
                db_info['replica_set'] = data.get('replica_set', '')
                db_info['tls'] = bool(data.get('tls', False))
                db_info['tls_ca_file'] = data.get('tls_ca_file', '')
            # Redis / Redis Cluster 专用参数透传
            if db_type in ('redis', 'redis-cluster'):
                db_info['seed_nodes'] = data.get('seed_nodes', '')
                db_info['tls_cert_key_file'] = data.get('tls_cert_key_file', '')
                db_info['tls_allow_invalid_certs'] = bool(data.get('tls_allow_invalid_certs', False))
            # SQL Server (JDBC) 双轨驱动参数透传
            if db_type == 'sqlserver_jdbc':
                for _mk in ('connection_mode', 'jdbc_url', 'instance_name',
                            'encrypt', 'trust_server_certificate'):
                    if data.get(_mk) is not None:
                        db_info[_mk] = data[_mk]
                # 未显式传入 connection_mode 时：sqlserver_jdbc 类型缺省走 jdbc
                if db_info.get('connection_mode') is None:
                    db_info['connection_mode'] = 'jdbc'
            # JDBC 驱动管理：手动输入的 驱动版本(driver_version) 与 Oracle SID 模式(use_sid)
            # （判定用单一注册源 JDBC_PLUGIN_TO_CATALOG，覆盖 6 插件 + 核心内置 dm/gbase）
            if db_type in JDBC_PLUGIN_TO_CATALOG:
                if data.get('driver_version') is not None:
                    db_info['driver_version'] = data.get('driver_version')
                if db_type == 'oracle_jdbc':
                    db_info['use_sid'] = bool(data.get('use_sid', False))

        if data.get('ssh_host'):
            db_info.update({
                'ssh_host':     data.get('ssh_host', ''),
                'ssh_port':     int(data.get('ssh_port', 22)),
                'ssh_user':     data.get('ssh_user', 'root'),
                'ssh_password': data.get('ssh_password', ''),
                'ssh_key_file': data.get('ssh_key_file', ''),
                'ssh_key_password': data.get('ssh_key_password',''),
                'ssh_ebpf':     data.get('ssh_ebpf', True),
                'ssh_tunnel':   bool(data.get('ssh_tunnel', False)),
            })

        task_id = str(uuid.uuid4())
        template_id = data.get('template_id') or None
        tasks[task_id] = {
            'id':            task_id,
            'db_type':       db_type,
            'db_info':       db_info,
            'datasource_id': data.get('datasource_id') or None,
            'template_id':   template_id,
            'chapter_ids':   chapter_ids,
            'inspector':     inspector_name,
            'status':        'running',
            'started_at':    datetime.datetime.now().isoformat()
        }
        db_info['_db_type'] = db_type
        # JVM 类型（HGDB/DB2/SQL Server-JDBC/oracle_jdbc）必须隔离到子进程执行，
        # 否则进程内 JVM 会钉死 gevent hub，导致「开始巡检」后界面/控制台均无输出。
        if db_type in JVM_INSPECTION_DB_TYPES:
            t = threading.Thread(
                target=_run_inspection_subprocess,
                args=(task_id, db_type, db_info, inspector_name, template_id, chapter_ids))
        else:
            t = threading.Thread(
                target=run_inspection_task,
                args=(task_id, db_info, inspector_name, template_id, chapter_ids))
        t.daemon = True
        t.start()
        return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'msg': repr(e)})



from modules.inspection.dal import (
    get_all_templates, get_template, get_templates_by_db_type,
    create_template, update_template,
    delete_template, get_chapters_by_template, get_chapter, create_chapter,
    update_chapter, delete_chapter, reorder_chapters,
    get_queries_by_chapter, get_query, create_query, update_query,
    delete_query, export_template, import_template,
    init_database as icfg_init_db,
    create_baseline, get_baselines_by_db_type, get_baseline,
    update_baseline, delete_baseline, init_default_baselines, force_reset_baselines,
)

# ── 基线配置 API ───────────────────────────────────────────

@app.route('/api/inspection/baselines', methods=['GET'])
def api_list_baselines():
    """获取基线配置列表"""
    try:
        db_type = request.args.get('db_type', '')
        if db_type:
            rows = get_baselines_by_db_type(db_type, enabled_only=False)
        else:
            conn = __import__('modules.inspection.dal', fromlist=['_']).get_db_connection()
            rows = [dict(r) for r in conn.execute(
                'SELECT * FROM inspection_baseline ORDER BY db_type, param_name'
            ).fetchall()]
            conn.close()
        return jsonify({'success': True, 'data': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines', methods=['POST'])
def api_create_baseline():
    """新增基线配置"""
    try:
        d = request.json
        bid = create_baseline(
            db_type=d.get('db_type', ''), param_name=d.get('param_name', ''),
            query_sql=d.get('query_sql', ''), operator=d.get('operator', '='),
            expected_value=d.get('expected_value'),
            expected_value_min=d.get('expected_value_min'),
            expected_value_max=d.get('expected_value_max'),
            risk_level=d.get('risk_level', 'MEDIUM'),
            description_zh=d.get('description_zh'),
            description_en=d.get('description_en'),
        )
        return jsonify({'success': True, 'message': '创建成功', 'data': {'id': bid}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines/<int:bid>', methods=['GET'])
def api_get_baseline(bid):
    """获取单条基线配置"""
    try:
        row = get_baseline(bid)
        if row:
            return jsonify({'success': True, 'data': row})
        return jsonify({'success': False, 'message': '未找到该基线配置'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines/<int:bid>', methods=['PUT'])
def api_update_baseline(bid):
    """更新基线配置"""
    try:
        d = request.json
        update_baseline(
            bid,
            param_name=d.get('param_name'),
            query_sql=d.get('query_sql'),
            operator=d.get('operator'),
            expected_value=d.get('expected_value'),
            expected_value_min=d.get('expected_value_min'),
            expected_value_max=d.get('expected_value_max'),
            risk_level=d.get('risk_level'),
            description_zh=d.get('description_zh'),
            description_en=d.get('description_en'),
        )
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines/<int:bid>', methods=['DELETE'])
def api_delete_baseline(bid):
    """删除基线配置"""
    try:
        delete_baseline(bid)
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines/init', methods=['POST'])
def api_init_default_baselines():
    """初始化默认基线配置（仅在首次使用该 db_type 时自动插入，不会覆盖已有数据）"""
    try:
        init_default_baselines()
        return jsonify({'success': True, 'message': '默认基线配置初始化成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/baselines/reset', methods=['POST'])
def api_force_reset_baselines():
    """手动强制重置基线配置。清空指定（或全部）db_type 的基线后重新插入默认值。
    注意：此操作不可逆，用户自定义的基线将被清除。"""
    try:
        icfg_init_db()
        data = request.get_json(silent=True) or {}
        db_type = data.get('db_type')
        force_reset_baselines(db_type=db_type)
        if db_type:
            msg = f'{db_type} 基线配置已重置'
        else:
            msg = '所有基线配置已重置'
        return jsonify({'success': True, 'message': msg})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})



# ── 服务器巡检阈值 API ──────────────
@app.route('/api/server_thresholds', methods=['GET'])
def api_get_server_thresholds():
    """获取服务器巡检阈值配置"""
    try:
        import sqlite3, os
        db_path = str(INSPECTION_DB)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute('SELECT key, value, value_str, description_zh, description_en FROM server_thresholds ORDER BY key')
        rows = cur.fetchall()
        conn.close()
        data = []
        for r in rows:
            data.append({
                'key': r['key'],
                'value': r['value'],
                'value_str': r['value_str'],
                'description_zh': r['description_zh'],
                'description_en': r['description_en'],
            })
        return jsonify({'success': True, 'data': data})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/server_thresholds', methods=['POST'])
def api_save_server_thresholds():
    """保存服务器巡检阈值配置（批量更新）"""
    try:
        import sqlite3, os, datetime
        db_path = str(INSPECTION_DB)
        items = request.get_json(force=True)
        if not isinstance(items, list):
            return jsonify({'success': False, 'message': '请求数据必须是数组'}), 400

        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        for item in items:
            k = item.get('key')
            v = item.get('value')
            if k is None:
                continue
            cur.execute(
                'UPDATE server_thresholds SET value=?, updated_at=? WHERE key=?',
                (v, now, k)
            )
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': '服务器阈值配置已保存'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


# ── 巡检模板 API ───────────────────────────────────────────

@app.route('/api/inspection/templates', methods=['GET'])
def api_list_icfg_templates():
    """获取巡检模板列表，支持按 db_type 过滤"""
    try:
        db_type = request.args.get('db_type')
        # 前端 db_type 简称 → 数据库 template 全称映射
        _DB_TYPE_MAP = {'pg': 'postgresql', 'dm': 'dm8', 'ivorysql': 'ivorysql'}
        if db_type:
            db_type = _DB_TYPE_MAP.get(db_type, db_type)
            rows = get_templates_by_db_type(db_type)
        else:
            rows = get_all_templates()
        return jsonify({'success': True, 'data': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates', methods=['POST'])
def api_create_icfg_template():
    """创建巡检模板"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        tid = create_template(
            db_type=d.get('db_type', ''),
            template_name=d.get('template_name', ''),
            template_name_en=d.get('template_name_en', ''),
            version=d.get('version', 'v1'),
            description=d.get('description', ''),
            is_default=1 if d.get('is_default') else 0,
        )
        return jsonify({'success': True, 'data': {'id': tid}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/<int:tid>', methods=['GET'])
def api_get_icfg_template(tid):
    """获取巡检模板详情"""
    try:
        row = get_template(tid)
        if row:
            return jsonify({'success': True, 'data': row})
        return jsonify({'success': False, 'message': '模板不存在'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/<int:tid>', methods=['PUT'])
def api_update_icfg_template(tid):
    """更新巡检模板"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        result = update_template(
            tid,
            template_name=d.get('template_name'),
            version=d.get('version'),
            description=d.get('description'),
            is_default=d.get('is_default'),
        )
        if not result:
            return jsonify({'success': False, 'message': '预置模板不能修改名称和版本'})
        return jsonify({'success': True, 'message': '模板更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/<int:tid>', methods=['DELETE'])
def api_delete_icfg_template(tid):
    """删除巡检模板（级联删除章节和查询）"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        delete_template(tid)
        return jsonify({'success': True, 'message': '模板删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/<int:tid>/export', methods=['GET'])
def api_export_icfg_template(tid):
    """导出巡检模板（含章节和查询）"""
    try:
        data = export_template(tid)
        return jsonify({'success': True, 'data': data})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/import', methods=['POST'])
def api_import_icfg_template():
    """导入巡检模板"""
    try:
        d = request.json
        result = import_template(
            d.get('template_config', {}),
            overwrite=d.get('overwrite', False),
        )
        return jsonify({'success': True, 'message': '模板导入成功 (ID: %d)' % result, 'data': {'id': result}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


# ── 章节管理 API ───────────────────────────────────────────

@app.route('/api/inspection/templates/<int:tid>/chapters', methods=['GET'])
def api_list_icfg_chapters(tid):
    """获取模板下的章节列表"""
    try:
        rows = get_chapters_by_template(tid)
        for ch in rows:
            queries = get_queries_by_chapter(ch['id'])
            ch['query_count'] = len(queries)
        return jsonify({'success': True, 'data': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/templates/<int:tid>/chapters', methods=['POST'])
def api_create_icfg_chapter(tid):
    """在模板下创建章节"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        cid = create_chapter(
            template_id=tid,
            chapter_number=d.get('chapter_number', 1),
            chapter_title_zh=d.get('chapter_title_zh', ''),
            chapter_title_en=d.get('chapter_title_en', ''),
            description=d.get('description', ''),
            enabled=1 if d.get('enabled', 1) else 0,
        )
        return jsonify({'success': True, 'data': {'id': cid}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/chapters/<int:cid>', methods=['GET'])
def api_get_icfg_chapter(cid):
    """获取章节详情"""
    try:
        row = get_chapter(cid)
        if row:
            return jsonify({'success': True, 'data': row})
        return jsonify({'success': False, 'message': '章节不存在'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/chapters/<int:cid>', methods=['PUT'])
def api_update_icfg_chapter(cid):
    """更新章节"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        update_chapter(
            cid,
            chapter_number=d.get('chapter_number'),
            chapter_title_zh=d.get('chapter_title_zh'),
            chapter_title_en=d.get('chapter_title_en'),
            description=d.get('description'),
            enabled=d.get('enabled'),
        )
        return jsonify({'success': True, 'message': '章节更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/chapters/<int:cid>', methods=['DELETE'])
def api_delete_icfg_chapter(cid):
    """删除章节（级联删除查询）"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        delete_chapter(cid)
        return jsonify({'success': True, 'message': '章节删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/chapters/reorder', methods=['POST'])
def api_reorder_icfg_chapters():
    """章节拖拽排序"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        template_id = d.get('template_id')
        chapter_ids = d.get('chapter_ids', [])
        reorder_chapters(template_id, chapter_ids)
        return jsonify({'success': True, 'message': '排序保存成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


# ── SQL 查询管理 API ───────────────────────────────────────

@app.route('/api/inspection/chapters/<int:cid>/queries', methods=['GET'])
def api_list_icfg_queries(cid):
    """获取章节下的查询列表"""
    try:
        rows = get_queries_by_chapter(cid)
        return jsonify({'success': True, 'data': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/chapters/<int:cid>/queries', methods=['POST'])
def api_create_icfg_query(cid):
    """在章节下创建查询"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        qid = create_query(
            chapter_id=cid,
            query_key=d.get('query_key', ''),
            query_sql=d.get('query_sql', ''),
            query_description_zh=d.get('query_description_zh', ''),
            query_description_en=d.get('query_description_en', ''),
            enabled=1 if d.get('enabled', 1) else 0,
        )
        return jsonify({'success': True, 'data': {'id': qid}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/queries/<int:qid>', methods=['GET'])
def api_get_icfg_query(qid):
    """获取查询详情"""
    try:
        row = get_query(qid)
        if row:
            return jsonify({'success': True, 'data': row})
        return jsonify({'success': False, 'message': '查询不存在'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/queries/<int:qid>', methods=['PUT'])
def api_update_icfg_query(qid):
    """更新查询"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        d = request.json
        update_query(
            qid,
            query_key=d.get('query_key'),
            query_sql=d.get('query_sql'),
            query_description_zh=d.get('query_description_zh'),
            query_description_en=d.get('query_description_en'),
            enabled=d.get('enabled'),
        )
        return jsonify({'success': True, 'message': '查询更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/inspection/queries/<int:qid>', methods=['DELETE'])
def api_delete_icfg_query(qid):
    """删除查询"""
    try:
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        # 写操作仅管理员（巡检配置管理：创建/保存/删除）
        if not session.get("is_admin", False):
            return jsonify({"success": False, "message": "只有管理员才能执行此操作"}), 403
        delete_query(qid)
        return jsonify({'success': True, 'message': '查询删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})



@app.route('/api/start_config_baseline', methods=['POST'])
def api_start_config_baseline():
    """启动配置基线检查任务"""
    try:
        data = request.json
        db_type = data.get('db_type', 'mysql')
        if db_type not in ('mysql', 'pg', 'ivorysql', 'halodb', 'oceanbase'):
            return jsonify({'ok': False, 'msg': 'Only MySQL, PostgreSQL, IvorySQL, HaloDB are supported'})

        db_info = {
            'host': data.get('host', ''),
            'port': int(data.get('port', 0) or (3306 if db_type == 'mysql' else 2881 if db_type == 'oceanbase' else 5432)),
            'user': data.get('user', ''),
            'password': data.get('password', ''),
            'database': data.get('database') or ('ivorysql' if db_type == 'ivorysql' else ('halo' if db_type == 'halodb' else ('postgres' if db_type == 'pg' else ''))),
            'label': data.get('name', data.get('host', 'unknown')),
            'db_type': db_type,
        }

        output_format = data.get('output_format', 'txt')

        task_id = str(uuid.uuid4())
        tasks[task_id] = {
            'id': task_id,
            'db_type': f'config_{db_type}',
            'db_info': db_info,
            'status': 'running',
            'started_at': datetime.datetime.now().isoformat()
        }
        t = threading.Thread(target=run_config_task, args=(task_id, db_info, output_format))
        t.daemon = True
        t.start()
        return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'msg': repr(e)})


@app.route('/api/test_server_ssh', methods=['POST'])
def api_test_server_ssh():
    """测试服务器 SSH 连接"""
    try:
        data = request.json or {}
        from modules.server.inspect import test_ssh_connection
        ok, msg = test_ssh_connection(
            ssh_host=data.get('ssh_host', ''),
            ssh_port=int(data.get('ssh_port', 22)),
            ssh_user=data.get('ssh_user', 'root'),
            ssh_password=data.get('ssh_password', ''),
            ssh_key_file=data.get('ssh_key_file', ''),
            ssh_key_password=data.get('ssh_key_password', ''),
        )
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/server_inspect', methods=['POST'])
def api_start_server_inspect():
    """启动服务器巡检任务（支持本地/远程）"""
    try:
        data = request.json or {}
        host_type = data.get('host_type', 'remote').strip()

        task_id = str(uuid.uuid4())
        tasks[task_id] = {
            'id': task_id,
            'db_type': 'server',
            'status': 'running',
            'started_at': datetime.datetime.now().isoformat(),
            'log': [],
        }

        if host_type == 'local':
            ssh_info = {'host_type': 'local'}
            t = threading.Thread(target=_run_server_inspect_task, args=(task_id, ssh_info))
            t.daemon = True
            t.start()
            return jsonify({'ok': True, 'task_id': task_id})
        else:
            ssh_host = data.get('ssh_host', '').strip()
            if not ssh_host:
                return jsonify({'ok': False, 'msg': '请填写 SSH 主机地址'})
            ssh_info = {
                'host_type': 'remote',
                'ssh_host': ssh_host,
                'ssh_port': int(data.get('ssh_port', 22)),
                'ssh_user': data.get('ssh_user', 'root'),
                'ssh_password': data.get('ssh_password', ''),
                'ssh_key_file': data.get('ssh_key_file', ''),
                'ssh_key_password': data.get('ssh_key_password', '')
            }
            t = threading.Thread(target=_run_server_inspect_task, args=(task_id, ssh_info))
            t.daemon = True
            t.start()
            return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


def _run_server_inspect_task(task_id, ssh_info):
    """后台执行服务器巡检"""
    emit = socketio.emit
    task = tasks.get(task_id)

    def _emit(event, data):
        msg = data.get('msg', '')
        if msg and task is not None:
            task.setdefault('log', []).append(msg)
        if event == 'log':
            _hub_log(msg, data.get('category', 'inspection'))
        emit(event, data, room=task_id)

    try:
        host_type = ssh_info.get('host_type', 'remote')

        if host_type == 'local':
            _emit('log', {'msg': f"[{_ts()}] 🖥️ 开始本机巡检..."})
            try:
                from modules.server.inspect import run_local_inspection, generate_server_report
                _emit('log', {'msg': f"[{_ts()}] 📡 正在采集本机系统信息..."})
                result = run_local_inspection()
            except Exception as e:
                _emit('error', {'msg': f"[{_ts()}] ❌ 本机巡检异常: {e}"})
                if task:
                    task['status'] = 'error'
                    task['error'] = str(e)
                return
        else:
            _emit('log', {'msg': f"[{_ts()}] 🖥️ 开始服务器巡检: {ssh_info['ssh_host']}:{ssh_info['ssh_port']}"})

            try:
                from modules.server.inspect import run_server_inspection, generate_server_report

                _emit('log', {'msg': f"[{_ts()}] 🔗 正在建立 SSH 连接..."})
                result = run_server_inspection(
                    ssh_host=ssh_info['ssh_host'],
                    ssh_port=ssh_info['ssh_port'],
                    ssh_user=ssh_info['ssh_user'],
                    ssh_password=ssh_info['ssh_password'],
                    ssh_key_file=ssh_info['ssh_key_file'],
                    ssh_key_password=ssh_info['ssh_key_password'],
                )
            except Exception as e:
                _emit('error', {'msg': f"[{_ts()}] ❌ 巡检异常: {e}"})
                if task:
                    task['status'] = 'error'
                    task['error'] = str(e)
                return

        if 'error' in result:
            _emit('error', {'msg': f"[{_ts()}] ❌ {result['error']}"})
            if task:
                task['status'] = 'error'
                task['error'] = result['error']
            return

        hostname = result.get('hostname', 'unknown')
        _emit('log', {'msg': f"[{_ts()}] [OK] 连接成功，主机名: {hostname}"})
        _emit('log', {'msg': f"[{_ts()}] 📊 健康评分: {result.get('health_score', 0)} 分 ({result.get('health_status', '')})"})

        for issue in result.get('issues', []):
            _emit('log', {'msg': f"[{_ts()}] [WARN] {issue}"})

        # 网络检测日志
        net = result.get('network', {})
        if net.get('ping'):
            for target, info in net['ping'].items():
                if info.get('ok'):
                    _emit('log', {'msg': f"[{_ts()}] 🌐 Ping {target}: {info.get('latency_ms', 0):.1f} ms"})
                else:
                    _emit('log', {'msg': f"[{_ts()}] ❌ Ping {target}: 超时"})

        # 服务状态日志
        services = result.get('services', [])
        running_count = sum(1 for s in services if s.get('status') == 'running')
        stopped_count = sum(1 for s in services if s.get('status') == 'stopped')
        if services:
            _emit('log', {'msg': f"[{_ts()}] 🔧 服务状态: {running_count} 运行中, {stopped_count} 已停止"})

        _emit('log', {'msg': f"[{_ts()}] 📄 正在生成巡检报告..."})
        ok, report_path = generate_server_report(result)

        if ok:
            _emit('log', {'msg': f"[{_ts()}] [OK] 报告已生成: {os.path.basename(report_path)}"})
        else:
            _emit('log', {'msg': f"[{_ts()}] [WARN] 报告生成失败: {report_path}"})
            report_path = None

        # 保存巡检历史
        try:
            from modules.server.inspect import save_server_inspection
            host = result.get('host', 'localhost') if ssh_info.get('host_type') == 'local' else ssh_info.get('ssh_host', 'unknown')
            port = 0 if ssh_info.get('host_type') == 'local' else ssh_info.get('ssh_port', 22)
            save_server_inspection(
                host=host,
                port=port,
                result=result,
                report_path=report_path or '',
            )
            _emit('log', {'msg': f"[{_ts()}] 💾 巡检历史已保存"})
        except Exception as e:
            _emit('log', {'msg': f"[{_ts()}] [WARN] 历史保存失败: {e}"})

        if task:
            task['status'] = 'done'
            task['result'] = result
            task['report_file'] = report_path
            task['report_name'] = os.path.basename(report_path) if report_path else ''

    except Exception as e:
        import traceback
        traceback.print_exc()
        _emit('error', {'msg': f"[{_ts()}] ❌ 巡检异常: {e}"})
        if task:
            task['status'] = 'error'
            task['error'] = str(e)


# ── 服务器巡检历史 API ──────────────────────────────────────────

@app.route('/api/server_inspect_history', methods=['GET'])
def api_server_inspect_history():
    """获取服务器巡检历史列表"""
    try:
        from modules.server.inspect import get_server_inspection_history
        host = request.args.get('host', '').strip() or None
        limit = int(request.args.get('limit', 50))
        history = get_server_inspection_history(host=host, limit=limit)
        return jsonify({'ok': True, 'history': history})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/server_inspect_history/<int:record_id>', methods=['GET'])
def api_server_inspection_detail(record_id):
    """获取单条巡检详情"""
    try:
        from modules.server.inspect import get_server_inspection_detail
        record = get_server_inspection_detail(record_id)
        if not record:
            return jsonify({'ok': False, 'msg': '记录不存在'}), 404
        return jsonify({'ok': True, 'record': record})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/server_inspect_history/<int:record_id>', methods=['DELETE'])
def api_delete_server_inspection(record_id):
    """删除巡检历史记录"""
    try:
        from modules.server.inspect import delete_server_inspection
        ok = delete_server_inspection(record_id)
        return jsonify({'ok': ok})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/server_inspect_share', methods=['POST'])
def api_server_inspect_share():
    """生成服务器巡检分享链接"""
    try:
        data = request.json or {}
        result = data.get('result', {})
        if not result:
            return jsonify({'ok': False, 'msg': '缺少巡检结果数据'})
        from modules.server.inspect import create_share
        title = f"服务器巡检 - {result.get('hostname', result.get('host', 'unknown'))}"
        share_id = create_share('server_inspect', title, result)
        share_url = f"/share/{share_id}"
        return jsonify({'ok': True, 'share_id': share_id, 'share_url': share_url})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/db_inspect_share', methods=['POST'])
def api_db_inspect_share():
    """生成数据库巡检分享链接"""
    try:
        data = request.json or {}
        result = data.get('result', {})
        task_id = data.get('task_id', '')
        if not result:
            return jsonify({'ok': False, 'msg': '缺少巡检结果数据'})
        # 翻译 issues 中的 i18n key，避免分享页面显示原始 key
        if 'issues' in result and isinstance(result.get('issues'), list):
            for item in result['issues']:
                if isinstance(item, dict):
                    if 'level' in item:
                        item['level'] = _tr(item['level'])
                    if 'description' in item:
                        item['description'] = _tr(item['description'])
                    if 'suggestion' in item:
                        item['suggestion'] = _tr(item['suggestion'])

        from modules.server.inspect import create_share
        db_type = result.get('db_type', '数据库')
        host = result.get('host', result.get('ip', 'unknown'))
        title = f"{db_type}巡检 - {host}"
        share_data = {'task_id': task_id, 'result': result}
        share_id = create_share('db_inspect', title, share_data)
        share_url = f"/share/{share_id}"
        return jsonify({'ok': True, 'share_id': share_id, 'share_url': share_url})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/share/<share_id>')
def view_share(share_id):
    """查看分享的巡检报告（独立页面，无导航）"""
    from modules.server.inspect import get_share
    share = get_share(share_id)
    if not share:
        return render_template('index.html'), 404
    return render_template('share.html',
                         share_id=share_id,
                         share_type=share['share_type'],
                         title=share['title'],
                         data_json=json.dumps(share['data'], ensure_ascii=False),
                         created_at=share['created_at'])


@app.route('/api/share/<share_id>', methods=['GET'])
def api_get_share(share_id):
    """获取分享数据的 API"""
    from modules.server.inspect import get_share
    share = get_share(share_id)
    if not share:
        return jsonify({'ok': False, 'msg': '分享链接不存在或已过期'})
    return jsonify({'ok': True, **share})


@app.route('/api/share/<share_id>', methods=['DELETE'])
def api_delete_share(share_id):
    """删除分享链接"""
    from modules.server.inspect import delete_share
    ok = delete_share(share_id)
    return jsonify({'ok': ok})


@app.route('/api/shares', methods=['GET'])
def api_list_shares():
    """获取所有分享链接列表"""
    try:
        from modules.server.inspect import list_shares
        shares = list_shares()
        return jsonify({'ok': True, 'shares': shares})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/start_index_health', methods=['POST'])
def api_start_index_health():
    """启动索引健康分析任务"""
    try:
        data = request.json
        db_type = data.get('db_type', 'mysql')
        if db_type not in ('mysql', 'pg', 'ivorysql', 'halodb', 'oceanbase'):
            return jsonify({'ok': False, 'msg': 'Only MySQL, PostgreSQL, IvorySQL, HaloDB are supported'})

        db_info = {
            'host': data.get('host', ''),
            'port': int(data.get('port', 0) or (3306 if db_type == 'mysql' else 2881 if db_type == 'oceanbase' else 5432)),
            'user': data.get('user', ''),
            'password': data.get('password', ''),
            'database': data.get('database') or ('ivorysql' if db_type == 'ivorysql' else ('halo' if db_type == 'halodb' else ('postgres' if db_type == 'pg' else ''))),
            'label': data.get('name', data.get('host', 'unknown')),
            'db_type': db_type,
        }

        output_format = data.get('output_format', 'txt')

        task_id = str(uuid.uuid4())
        tasks[task_id] = {
            'id': task_id,
            'db_type': f'index_{db_type}',
            'db_info': db_info,
            'status': 'running',
            'started_at': datetime.datetime.now().isoformat()
        }
        t = threading.Thread(target=run_index_task, args=(task_id, db_info, output_format))
        t.daemon = True
        t.start()
        return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'msg': repr(e)})


@app.route('/api/task_status/<task_id>')
def api_task_status(task_id):
    task = tasks.get(task_id)
    if not task:
        return jsonify({'ok': False, 'msg': _t('webui.task_not_found')}), 404
    offset = int(request.args.get('offset', 0))
    log_list = task.get('log', [])
    result = task.get('result', {})

    # 翻译 result.issues 中的 i18n key，确保前端拿到的是中文
    if isinstance(result, dict) and 'issues' in result and isinstance(result.get('issues'), list):
        for item in result['issues']:
            if isinstance(item, dict):
                if 'level' in item:
                    item['level'] = _tr(item['level'])
                if 'description' in item:
                    item['description'] = _tr(item['description'])
                if 'suggestion' in item:
                    item['suggestion'] = _tr(item['suggestion'])

    resp = {
        'ok': True,
        'status': task.get('status', 'running'),
        'log': log_list[offset:],
        'offset': len(log_list),
        'auto_analyze': task.get('auto_analyze', []),
        'result': result if isinstance(result, dict) else {},
        'report_file': task.get('report_file', ''),
        'report_name': task.get('report_name', ''),
    }
    if isinstance(result, dict):
        resp.update(result)
    return jsonify(resp)


# 定时调度 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/scheduler/jobs', methods=['GET'])
def api_scheduler_list():
    """列出所有定时任务"""
    try:
        sm = _get_scheduler()
        return jsonify({'ok': True, 'jobs': sm.list_jobs()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


def _default_inspector_name():
    """巡检人员默认值：优先当前登录用户，其次 DBCheck。

    此前硬编码为 'Jack'，导致所有定时巡检报告的封面都写着同一个名字。
    """
    try:
        from flask import session
        name = (session.get('display_name') or session.get('username') or '').strip()
        if name:
            return name
    except Exception:
        pass
    return 'DBCheck'


def _build_scheduler_job_cfg(data, job_id):
    """根据请求数据构建定时任务配置（不含 enabled，由调用方决定启用状态）"""
    datasource_id = data.get('datasource_id')
    if datasource_id:
        return {
            'id': job_id,
            'name': data.get('name', '定时巡检'),
            'inspector_name': (data.get('inspector_name') or '').strip() or _default_inspector_name(),
            'notify_on_done': bool(data.get('notify_on_done', True)),
            'cron': data.get('cron', {}),
            'template_id': data.get('template_id') or None,
            'db_info': {
                'datasource_id': datasource_id,
                'label': data.get('label', datasource_id),
            }
        }
    return {
        'id': job_id,
        'name': data.get('name', '定时巡检'),
        'db_type': data.get('db_type', 'mysql'),
        'inspector_name': (data.get('inspector_name') or '').strip() or _default_inspector_name(),
        'notify_on_done': bool(data.get('notify_on_done', True)),
        'cron': data.get('cron', {}),
        'template_id': data.get('template_id') or None,
        'db_info': {
            'label': data.get('label', ''),
            'db_type': data.get('db_type', 'mysql'),
            'host': data.get('host', ''),
            'port': int(data.get('port', 0) or 3306),
            'user': data.get('user', ''),
            'password': data.get('password', ''),
            'database': data.get('database', ''),
            'service_name': data.get('service_name', None),
            'sid': data.get('sid', None),
            'sysdba': bool(data.get('sysdba', False)),
            'ssh_host': data.get('ssh_host', None),
            'ssh_port': int(data.get('ssh_port', 22) or 22),
            'ssh_user': data.get('ssh_user', None),
            'ssh_password': data.get('ssh_password', ''),
            'ssh_key_file': data.get('ssh_key_file', ''),
            # JDBC 驱动管理：驱动版本与 Oracle SID 模式（前端 saveJob 已透传，此前被丢弃）
            'driver_version': data.get('driver_version') or None,
            'use_sid': bool(data.get('use_sid', False)),
        }
    }


@app.route('/api/scheduler/jobs', methods=['POST'])
def api_scheduler_add():
    """添加定时任务"""
    try:
        data = request.json
        if not data:
            return jsonify({'ok': False, 'error': 'No data provided'}), 400

        # 验证必需字段
        job_id = data.get('id') or str(uuid.uuid4())
        cron = data.get('cron', {})
        if not cron:
            return jsonify({'ok': False, 'error': 'Cron expression required'}), 400

        # 如果指定了数据源，检查 Pro 模块是否可用
        datasource_id = data.get('datasource_id')
        if datasource_id:
            try:
                from modules.pro import get_instance_manager
            except ImportError:
                return jsonify({'ok': False, 'error': '使用数据源需要安装 Pro 模块，请先安装 Pro 版本'}), 400

        job_cfg = _build_scheduler_job_cfg(data, job_id)
        job_cfg['enabled'] = True

        sm = _get_scheduler()
        success = sm.add_job(job_cfg)
        if success:
            return jsonify({'ok': True, 'job_id': job_id, 'msg': 'Task added successfully'})
        else:
            return jsonify({'ok': False, 'error': 'Failed to add task (check cron expression)'}), 400
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/jobs/<job_id>', methods=['PUT'])
def api_scheduler_update(job_id):
    """更新定时任务配置"""
    try:
        data = request.json
        if not data:
            return jsonify({'ok': False, 'error': 'No data provided'}), 400

        cron = data.get('cron', {})
        if not cron:
            return jsonify({'ok': False, 'error': 'Cron expression required'}), 400

        # 如果指定了数据源，检查 Pro 模块是否可用
        datasource_id = data.get('datasource_id')
        if datasource_id:
            try:
                from modules.pro import get_instance_manager
            except ImportError:
                return jsonify({'ok': False, 'error': '使用数据源需要安装 Pro 模块，请先安装 Pro 版本'}), 400

        job_cfg = _build_scheduler_job_cfg(data, job_id)
        sm = _get_scheduler()
        if sm.update_job(job_id, job_cfg):
            return jsonify({'ok': True, 'job_id': job_id, 'msg': 'Task updated successfully'})
        return jsonify({'ok': False, 'error': 'Task not found or invalid cron expression'}), 404
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/jobs/<job_id>', methods=['DELETE'])
def api_scheduler_delete(job_id):
    """删除定时任务"""
    try:
        sm = _get_scheduler()
        success = sm.remove_job(job_id)
        return jsonify({'ok': success, 'msg': 'Task deleted' if success else 'Task not found'})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/jobs/<job_id>/toggle', methods=['POST'])
def api_scheduler_toggle(job_id):
    """启用/禁用定时任务"""
    try:
        data = request.json
        enabled = bool(data.get('enabled', True))
        sm = _get_scheduler()
        sm.toggle_job(job_id, enabled)
        return jsonify({'ok': True, 'enabled': enabled})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/jobs/<job_id>/run', methods=['POST'])
def api_scheduler_run_now(job_id):
    """立即执行定时任务（手动触发）"""
    try:
        sm = _get_scheduler()
        success = sm.run_job_now(job_id)
        return jsonify({'ok': success, 'msg': 'Task triggered' if success else 'Task not found'})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/reload', methods=['POST'])
def api_scheduler_reload():
    """从配置文件重载定时任务（用户手工编辑 scheduler_jobs.json 后可立即生效）"""
    try:
        sm = _get_scheduler()
        affected = sm.reload_from_disk()
        return jsonify({'ok': True, 'affected': affected,
                        'msg': '已重载 %d 个任务' % affected})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/scheduler/jobs/<job_id>/cancel', methods=['POST'])
def api_scheduler_cancel(job_id):
    """中止该任务当前正在执行的巡检（#64）

    与 toggle(禁用) 的区别：禁用只阻止下次触发，这里直接打断当前这次。
    """
    try:
        sm = _get_scheduler()
        ok, msg = sm.cancel_job(job_id)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
# 通知配置 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/notifier/config', methods=['GET'])
def api_notifier_get():
    """获取通知配置（隐藏密码），并附带当前实际生效的报告链接基址。"""
    try:
        from modules.notify import get_notifier_config, resolve_report_base_url
        cfg = get_notifier_config()
        # 与后台调度器用同一套决策逻辑，保证设置页展示的就是邮件里会用的地址
        cfg['report_base_url_effective'] = resolve_report_base_url(
            remembered_base_url=app.config.get('REMEMBERED_BASE_URL') or '')
        return jsonify({'ok': True, 'config': cfg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/notifier/config', methods=['POST'])
def api_notifier_save():
    """保存通知配置（邮件 / Webhook / 报告基址 / 告警通知策略）。

    alert_policy 无效或为空时抛 ValueError → 400 + 明确中文提示，
    不会静默写入破坏原有策略。
    """
    # 写操作仅管理员：邮件凭据 / Webhook 密钥 / 告警策略均为全局敏感配置，
    # 普通用户不得改动（与 /api/report/template、/api/inspection/templates 同口径）。
    if not session.get('is_admin', False):
        return jsonify({'ok': False, 'error': '只有管理员才能修改通知配置'}), 403
    try:
        data = request.json or {}
        from modules.notify import save_notifier_config
        save_notifier_config(
            email_cfg=data.get('email'),
            webhook_cfg=data.get('webhook'),
            # 用 in 区分「未传」（邮件 / Webhook 各自的保存请求，不能误清空）
            # 与「传空串」（管理员主动清空，回退到自动探测）
            report_base_url=data.get('report_base_url') if 'report_base_url' in data else None,
            alert_policy=data.get('alert_policy') if 'alert_policy' in data else None
        )
        return jsonify({'ok': True, 'msg': 'Configuration saved'})
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/notifier/test-email', methods=['POST'])
def api_notifier_test_email():
    """测试邮件发送（真正发送测试邮件）"""
    # 与配置保存同口径：真正对外发信的操作仅管理员，避免被滥用群发。
    if not session.get('is_admin', False):
        return jsonify({'ok': False, 'error': '只有管理员才能发送测试邮件'}), 403
    try:
        data = request.json or {}
        from modules.notify import EmailNotifier, _load_config

        cfg = data.get('email', {})

        # 密码是 *** 或空时，从已保存配置加载真实密码
        saved = _load_config()
        saved_email = saved.get('email', {})
        if not cfg.get('password') or cfg.get('password') == '***':
            cfg['password'] = saved_email.get('password', '')

        notifier = EmailNotifier(cfg)

        # 收件人：优先用请求中的 test_recipients，否则用配置中的 recipients
        recipients = data.get('test_recipients') or notifier.recipients
        if not recipients:
            return jsonify({'ok': False, 'msg': '请填写收件人邮箱地址'}), 400

        ok, error_msg = notifier.send_test(recipients)
        if ok:
            return jsonify({'ok': True, 'msg': '测试邮件已发送，请查收收件箱'})
        return jsonify({'ok': False, 'msg': error_msg or '邮件发送失败，请检查 SMTP 配置'}), 500
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500


@app.route('/api/notifier/test-webhook', methods=['POST'])
def api_notifier_test_webhook():
    """测试 Webhook"""
    # 与配置保存同口径：真正对外发送请求的操作仅管理员。
    if not session.get('is_admin', False):
        return jsonify({'ok': False, 'error': '只有管理员才能发送测试 Webhook'}), 403
    try:
        data = request.json or {}
        from modules.notify import WebhookNotifier
        cfg = data.get('webhook', {})
        notifier = WebhookNotifier(cfg)
        ok, msg = notifier.test_connection()
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

# ── 启动 ────────────────────────────────────────────────────


# ═══════════════════════════════════════════════════════
#  RAG 知识库 API
# ═══════════════════════════════════════════════════════

def _get_rag_manager():
    """延迟导入并初始化 RAGManager — 全局单例，确保进度字典共享"""
    global _rag_manager
    if _rag_manager is None:
        try:
            from modules.rag.manager import RAGManager
            _rag_manager = RAGManager()
        except Exception as e:
            return None
    return _rag_manager

@app.route('/api/rag/documents', methods=['GET'])
def api_rag_list_documents():
    mgr = _get_rag_manager()
    if mgr is None:
        return jsonify({'ok': False, 'error': 'RAG 模块未加载，请检查 Embedding 服务连接'})
    try:
        docs = mgr.list_documents()
        return jsonify({'ok': True, 'documents': docs})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/rag/documents', methods=['POST'])
def api_rag_upload_document():
    """异步上传文档 — 立即返回 task_id，前端轮询进度"""
    mgr = _get_rag_manager()
    if mgr is None:
        return jsonify({'ok': False, 'error': 'RAG 模块未加载'})
    try:
        if 'file' not in request.files:
            return jsonify({'ok': False, 'error': '未收到文件'})
        f = request.files['file']
        db_type = request.form.get('db_type', 'all')
        title = request.form.get('title', '')
        if not title:
            title = f.filename
        # 保存到临时文件
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(f.filename)[1])
        f.save(tmp.name)
        tmp.close()
        # 启动异步上传，立即返回 task_id（临时文件由后台线程清理）
        task_id = mgr.start_upload(tmp.name, db_type, title, delete_after=True)
        return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/rag/upload-progress/<task_id>', methods=['GET'])
def api_rag_upload_progress(task_id):
    """查询上传任务进度"""
    mgr = _get_rag_manager()
    if mgr is None:
        return jsonify({'ok': False, 'error': 'RAG 模块未加载'})
    try:
        prog = mgr.get_upload_progress(task_id)
        if prog is None:
            return jsonify({'ok': False, 'error': '任务不存在'})
        return jsonify({'ok': True, **prog})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/rag/documents/<path:doc_id>', methods=['DELETE'])
def api_rag_delete_document(doc_id):
    mgr = _get_rag_manager()
    if mgr is None:
        return jsonify({'ok': False, 'error': 'RAG 模块未加载'})
    try:
        ok, _ = mgr.delete_document(doc_id)
        return jsonify({'ok': ok})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

# ═══════════════════════════════════════════════════════════
#  实时监控 API
# ═══════════════════════════════════════════════════════════

@app.route('/monitor-screen')
def monitor_screen_page():
    """监控大屏 — 独立全屏页（脱离主框架，可新标签打开 / 投屏）。"""
    from flask import session, redirect
    if not session.get('user_id'):
        return redirect(ctx_url('/um/login'))
    # 大屏页文案走 i18n：一次取齐注入模板（JS 内再经 tojson 使用）
    _keys = ['probe', 'subtitle', 'k_online', 'k_warn', 'k_crit', 'k_conn', 'k_qps', 'k_tps',
             'k_disabled',
             'btn_fs', 'topo_title', 'qps_top', 'conn_util_top', 'conns_top', 'trend',
             'tbs_top', 'tbs_used_top', 'tbs_cap_top', 'tbs_analyze_hint', 'repl_top', 'repl_no_data', 'lock_top', 'slowq_top', 'health',
             'trend_global', 'trend_by_inst', 'fresh_label', 'fresh_stale',
             'st_ok', 'st_warn', 'st_crit', 'st_down', 'st_pending', 'st_unsupported',
             'node_status', 'node_conn', 'node_slowq', 'node_tbs', 'node_cap', 'node_repl',
             'no_data', 'loading', 'loading_hard', 'loading_banner',
             'fetch_error', 'guide_no_collector', 'guide_no_instance',
             'ticker_label', 'ticker_empty', 'running', 'stopped',
             'instances', 'fold_tip', 'total_n', 'n_hosts',
             'd_status', 'd_type', 'd_addr', 'd_conn', 'd_active', 'd_util', 'd_qps',
             'd_slowq', 'd_locks', 'd_repl', 'd_tbs', 'd_cap', 'd_tbs_used', 'd_cache',
             'hint_vss', 'hint_stat', 'ssh', 'err_title',
             'th_title', 'th_conn_util', 'th_tbs_free', 'th_repl_lag', 'th_locks',
             'th_warn', 'th_crit', 'th_save', 'th_reset', 'th_saved', 'th_btn', 'th_tip',
             'hist_btn', 'hist_tip', 'hist_live', 'hist_1h', 'hist_6h', 'hist_24h', 'hist_7d', 'hist_title',
             'dt_overview', 'dt_conn', 'dt_slow', 'dt_tbs', 'dt_loading', 'dt_no_conn', 'dt_no_slow', 'dt_rows',
             'dt_conn_pending', 'dt_capacity', 'dt_conn_nosql', 'dt_slow_nosql',
             'hist_ns', 'view_matrix', 'view_topo', 'f_all', 'crit_first', 'matrix_title',
             # 监控大屏「数字孪生」3D 园区视图（按需加载）
             'view_vr', 'vr_title', 'vr_decor', 'vr_decor_tip', 'vr_reset',
             'vr_hint', 'vr_tip_click', 'vr_flow', 'vr_cluster',
             'vr_name', 'vr_port', 'vr_sec_source', 'vr_sec_live', 'vr_park_unit',
             'vr_core_sub', 'vr_park_empty',
             # 数字孪生增强：布局模式 / 高度指标 / 标签 / 异常聚焦 / 动画 / 环境类型筛选
             'vr_layout_label', 'vr_layout_full', 'vr_layout_compact', 'vr_layout_tip',
             'vr_metric_label', 'vr_metric_tip',
             'vr_m_qps', 'vr_m_tps', 'vr_m_conn', 'vr_m_conn_util',
             'vr_m_cpu', 'vr_m_mem', 'vr_m_tbs',
             'vr_m_short_qps', 'vr_m_short_tps', 'vr_m_short_conn', 'vr_m_short_conn_util',
             'vr_m_short_cpu', 'vr_m_short_mem', 'vr_m_short_tbs',
             'vr_labels_label', 'vr_labels_tip', 'vr_lm_all', 'vr_lm_abnormal', 'vr_lm_hidden',
             'vr_labelcount_tip', 'vr_density', 'vr_density_tip',
             'vr_focus', 'vr_focus_tip', 'vr_prev', 'vr_next',
             'vr_anim', 'vr_anim_tip',
             'vr_cruise', 'vr_cruise_stop', 'vr_cruise_tip',
             'vr_cap', 'vr_cap_tip',
             'vr_kpi', 'vr_kpi_tip', 'vr_kpi_inst', 'vr_kpi_abn', 'vr_kpi_sla', 'vr_kpi_qps',
             # 折叠可见性（显示 N / 共 M）与投屏展示模式
             'vr_vis_fmt', 'vr_vis_folded', 'vr_vis_tip',
             'vr_present', 'vr_present_tip', 'vr_present_exit', 'vr_present_hint',
             # 色盲友好形状编码（第7条）
             'vr_cb_tip', 'vr_cb_crit', 'vr_cb_down',
             'vr_env_label', 'vr_type_label', 'vr_type_all', 'vr_type_some',
             'vr_more_title', 'vr_more_sub', 'vr_more_close',
             'vr_more_agg',
             # 悬停卡增强字段：版本 / TPS / 连接总数 / 连接使用率 / 最后采集 / 趋势 / 异常原因
             'vr_tip_version', 'vr_tip_tps', 'vr_tip_conn_total', 'vr_tip_conn_util',
             'vr_tip_last_ts', 'vr_tip_trend', 'vr_tip_err',
             'hm_title', 'hm_inst', 'hm_qps', 'hm_conn', 'hm_tbs', 'hm_risk', 'hm_tip',
             'role_primary', 'role_standby', 'adg_link',
             'host_title', 'host_no_data', 'host_col_inst', 'host_col_cpu', 'host_col_mem',
             'host_col_swap', 'host_col_load', 'host_col_src',
             'host_src_ebpf', 'host_src_psutil', 'host_src_shell', 'host_src_local',
             'host_src_unavailable', 'host_src_none', 'host_spark_wait',
             # 宿主采集中断时显示「历史数据 · 最后采样时刻」，不再把旧值当实时值
             'host_stale', 'host_stale_tip', 'host_spark_stale',
             'host_qps_fallback',
             'group_filter', 'group_all']
    S = {k: _t('webui.screen_' + k) for k in _keys}
    # 主题下拉：复用主界面既有 webui.theme.* 文案，保持 10 套主题命名一致
    _theme_order = ['dark', 'raccoon', 'abyss', 'jade', 'titanium',
                    'light', 'dawn', 'celadon', 'pearl', 'violet',
                    'orchid', 'avocado', 'hermes', 'sky', 'rose']
    S['theme_order'] = _theme_order
    S['theme_labels'] = {k: _t('webui.theme.' + k) for k in _theme_order}
    S['theme_select_title'] = _t('webui.theme_select_title')
    # 整体 SLA 汇总卡（issue #69）：点进在线率报表页看明细
    S['k_sla'] = _t('sla.screen_card', default='整体 SLA（30 天）')
    S['k_sla_tip'] = _t('webui.sla_desc', default='点击查看在线率报表')
    S['k_sla_cta'] = _t('sla.screen_cta', default='查看报表')
    # 环境分组内部值为英文 code，大屏按当前语言翻译显示（issue #73）
    S['group_labels'] = {
        code: _t('webui.group.' + code, default=label)
        for code, label in (('production', '生产'), ('test', '测试'), ('development', '开发'))
    }
    # 实例矩阵分页轮播（issue #77）：文案走 i18n，缺键时中文兜底
    S['matrix_auto'] = _t('webui.screen_matrix_auto', default='自动轮播')
    S['matrix_auto_tip'] = _t('webui.screen_matrix_auto_tip',
                              default='开启后每 8 秒翻到下一屏；鼠标悬停或打开详情时暂停')
    # 辅助面板独立缩小/恢复：文案走 i18n，缺键时复用首页大屏折叠/展开文案
    #（webui.home_dashboard_collapse / _expand 在 9 个语言包中均有，天然多语言；
    #   最终兜底为中文「缩小/恢复」，同 issue #77 惯例）
    S['panel_collapse'] = _t('webui.screen_panel_collapse',
                              default='webui.home_dashboard_collapse')
    S['panel_expand'] = _t('webui.screen_panel_expand',
                            default='webui.home_dashboard_expand')
    # 数据源维护模式：矩阵筛选芯片 + 健康矩阵徽标文案（缺键时中文兜底，同 issue #77 惯例）
    S['f_maint'] = _t('webui.screen_maint_filter', default='维护')
    S['maint_badge'] = _t('webui.screen_maint_badge', default='维护中')
    S['maint_paused_badge'] = _t('webui.screen_maint_paused_badge', default='监控停用')
    # UI 显示偏好：大屏标题显示设置（四种标题模式 + 版本号独立显隐）。
    # 文案走 i18n，缺键时中文兜底（同 issue #77 惯例），兼容未更新的语言包。
    for _ds_k, _ds_d in (
        ('ds_btn', '显示设置'),
        ('ds_title', '显示设置'),
        ('ds_tip', '配置大屏标题与版本号的显示方式，设置自动保存到本机浏览器'),
        ('ds_mode_label', '标题模式'),
        ('ds_mode_original', '原始品牌'),
        ('ds_mode_generic', '通用标题'),
        ('ds_mode_custom', '自定义标题'),
        ('ds_mode_hidden', '隐藏标题'),
        ('ds_generic_title', '数据库监控大屏'),
        ('ds_custom_label', '自定义标题内容'),
        ('ds_custom_ph', '输入企业内部监控大屏名称'),
        ('ds_version_label', '显示版本号'),
        ('ds_saved', '显示设置已保存'),
        ('ds_reset', '已恢复默认显示设置'),
        # 企业品牌自定义（feature/dashboard-branding-layout）：Logo 管理文案
        ('ds_logo_label', '企业 Logo'),
        ('ds_logo_tip', '上传大屏展示的企业 Logo，支持 PNG/JPG/WebP，显示高度可调'),
        ('ds_logo_upload', '上传 Logo'),
        ('ds_logo_replace', '更换 Logo'),
        ('ds_logo_delete', '删除 Logo'),
        ('ds_logo_height', '显示高度'),
        ('ds_logo_reuse_report', '复用报告模板企业 Logo'),
        ('ds_logo_none', '未设置 Logo'),
        ('ds_logo_saved', '大屏 Logo 已保存'),
        ('ds_logo_deleted', '大屏 Logo 已删除'),
        ('ds_logo_err_type', '仅支持 PNG/JPG/WebP 格式'),
        ('ds_logo_err_size', 'Logo 文件不能超过 1 MB'),
        ('ds_logo_err_dim', 'Logo 尺寸需在 16 ~ 8192 像素之间'),
        # 数字孪生品牌联动（feature/dashboard-branding-layout）：VR 继承大屏品牌配置
        ('ds_vr_label', '数字孪生品牌'),
        ('ds_vr_tip', '数字孪生默认继承大屏品牌配置，可单独覆盖孪生简称与数据核心名称'),
        ('ds_vr_abbr_label', '孪生简称'),
        ('ds_vr_abbr_ph', '如 RX 或企业简称'),
        ('ds_vr_core_label', '数据核心名称'),
        ('ds_vr_core_ph', '如 数据核心'),
        ('ds_vr_sub_label', '核心副标题'),
        ('ds_vr_sub_ph', '可选，如 2026 容量规划'),
        ('ds_vr_generic_main', '数据库监控中心'),
    ):
        S[_ds_k] = _t('webui.screen_' + _ds_k, default=_ds_d)
    return render_template('monitor_screen.html', version=__version__, S=S)

@app.route('/api/dashboard/overview', methods=['GET'])
def api_dashboard_overview():
    """大屏聚合数据：KPI + 分组 + TopN + 告警 + 拓扑节点，一次请求全部返回。"""
    try:
        from modules.monitor.screen_metrics import get_screen_collector, build_overview
        # 分组筛选只作用于大屏展示：在聚合层过滤 nodes，不触碰采集/告警规则
        group = (request.args.get('group') or '').strip()
        return jsonify(build_overview(get_screen_collector(), group=group))
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/dashboard/host-series', methods=['GET'])
def api_dashboard_host_series():
    """大屏「宿主资源」折线图的历史序列（按需拉取，不参与 15s 常规轮询）。

    数据源为常驻 MetricsCollector 的快照存储（每 30s 一点、每实例环形保留
    2000 点）。前端仅在首次进入大屏与退出历史回放时拉一次回填，之后用
    overview 当前帧增量追加——避免每轮轮询都解析大量历史 payload。

    query:
      limit  每实例返回点数，默认 60（≈30 分钟），上限 240
      ids    逗号分隔的实例 id；缺省为当前快照中的全部实例
    """
    try:
        from modules.monitor.screen_metrics import (
            get_screen_collector, _read_host_series,
        )
        try:
            limit = int(request.args.get('limit', '60'))
        except (TypeError, ValueError):
            limit = 60
        limit = max(1, min(240, limit))

        ids_arg = (request.args.get('ids') or '').strip()
        if ids_arg:
            iids = [x.strip() for x in ids_arg.split(',') if x.strip()]
            names = {}
        else:
            snap = (get_screen_collector().get_snapshot() or {})
            iids = list(snap.keys())
            names = {iid: (snap[iid].get('name') or iid) for iid in iids}

        series = {}
        for iid in iids:
            pts = _read_host_series(iid, limit)
            if pts:
                series[iid] = {'name': names.get(iid, iid), 'points': pts}
        return jsonify({'ok': True, 'limit': limit, 'series': series})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:300]})


@app.route('/api/dashboard/instance/<iid>', methods=['GET'])
def api_dashboard_instance(iid):
    """单实例下钻明细：概览节点 + 连接/会话逐行 + 慢查询逐行。

    明细由 ScreenCollector 在采集时已截顶脱敏存入快照（conn_rows/slow_rows），
    此处直接透出，不引入新 SQL。"""
    try:
        from modules.monitor.screen_metrics import get_screen_collector, _build_nodes
        c = get_screen_collector()
        snap = c.get_snapshot()
        if iid not in snap:
            return jsonify({'ok': False, 'msg': 'instance not found or not yet collected',
                            'iid': iid})
        node = _build_nodes({iid: snap[iid]})[0]
        return jsonify({
            'ok': True, 'iid': iid,
            'info': node,
            'conn_rows': snap[iid].get('conn_rows') or [],
            'slow_rows': snap[iid].get('slow_rows') or [],
            'conn_err': snap[iid].get('conn_err') or '',
            'conn_no_sessions': bool(snap[iid].get('conn_no_sessions')),
        })
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:300], 'iid': iid})


@app.route('/api/dashboard/thresholds', methods=['GET'])
def api_dashboard_thresholds():
    """获取当前大屏告警阈值。"""
    try:
        from modules.monitor.screen_metrics import get_screen_collector
        return jsonify({'ok': True, 'data': get_screen_collector().get_thresholds()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/dashboard/thresholds', methods=['POST'])
def api_dashboard_thresholds_set():
    """更新大屏告警阈值（运行时生效，持久化到 monitor_thresholds.json）。"""
    try:
        from modules.monitor.screen_metrics import get_screen_collector
        data = request.get_json(force=True, silent=True) or {}
        result = get_screen_collector().set_thresholds(data)
        return jsonify({'ok': True, 'data': result})
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/dashboard/history/overview', methods=['GET'])
def api_dashboard_history_overview():
    """历史回放：按时间范围 + 时间点 at 聚合出 overview 结构（仅非敏感字段落库后回放）。"""
    try:
        from modules.monitor.screen_metrics import build_history_overview
        import time as _t
        now = _t.time()
        to_ts = float(request.args.get('to', now))
        span = float(request.args.get('span', 3600))
        from_ts = float(request.args.get('from', to_ts - span))
        at_ts = float(request.args.get('at', to_ts))
        group = (request.args.get('group') or '').strip()
        ov = build_history_overview(from_ts, to_ts, at_ts, group=group)
        ov['history'] = True
        ov['at'] = at_ts
        ov['from'] = from_ts
        ov['to'] = to_ts
        return jsonify(ov)
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


# ── 在线率 / SLA（issue #69）───────────────────────────────────────
def _sla_request_range():
    """解析 from/to（epoch 秒）；默认最近 30 天，最长 366 天。"""
    now = time.time()
    try:
        to_ts = float(request.args.get('to', now))
    except (TypeError, ValueError):
        to_ts = now
    try:
        from_ts = float(request.args.get('from', to_ts - 30 * 86400))
    except (TypeError, ValueError):
        from_ts = to_ts - 30 * 86400
    if to_ts <= from_ts or (to_ts - from_ts) > 366 * 86400:
        raise ValueError('时间范围无效')
    return from_ts, to_ts


def _sla_visible_instances():
    """返回 (身份, {iid: 展示信息})；只保留当前身份可见的数据源。"""
    from modules.pro.instance_manager import get_instance_manager
    from modules.access import principal_from_session, filter_visible
    user = principal_from_session()
    rows = filter_visible(
        user, get_instance_manager().get_all_instances(mask_password=True),
        'instance')
    mapping = {}
    for inst in rows:
        iid = str(inst.get('id') or '')
        if iid:
            mapping[iid] = {
                'name': inst.get('name') or iid,
                'group': inst.get('group') or 'development',
                'db_type': inst.get('db_type') or '',
            }
    return user, mapping


def _sla_filter_iids(mapping, group):
    group = (group or '').strip()
    if not group or group in ('__all__', 'all'):
        return list(mapping)
    # 兼容老链接/老书签里的中文分组名与 default，统一映射到英文 code（issue #74）
    try:
        from modules.pro.instance_manager import LEGACY_GROUP_MAP
        group = LEGACY_GROUP_MAP.get(group, group)
    except Exception:
        group = {'生产': 'production', '测试': 'test',
                 '开发': 'development', 'default': 'development'}.get(group, group)
    return [iid for iid, info in mapping.items() if info.get('group') == group]


def _sla_disabled_intervals(mapping, from_ts, to_ts):
    """汇总各数据源的「停用」排除区间（epoch 秒），供 build_sla_report 扣减。

    只取生命周期停用区间：计划内维护（sla_exclude=1 的维护窗口）由
    build_sla_report 自动从维护存储读取（maintenance 参数缺省时），无需在此
    合并；两来源在统计函数内按并集处理，重叠只扣一次。停用记录未闭合（还在
    停用中）时取窗口末端 to_ts，不取 now，避免未来时间污染统计窗口。

    mapping 为当前身份可见的 {iid: 展示信息}，只返回其中出现的 iid，避免把
    用户无权看到的数据源区间带进报表。
    """
    from modules.pro.instance_manager import get_instance_manager
    im = get_instance_manager()
    out = {}
    try:
        lc = im.get_disabled_intervals(
            datetime.datetime.fromtimestamp(from_ts),
            datetime.datetime.fromtimestamp(to_ts))
        for iid, ivs in (lc or {}).items():
            norm = []
            for s, e in ivs:
                try:
                    norm.append((s.timestamp(), e.timestamp()))
                except (AttributeError, OSError, OverflowError, ValueError):
                    continue
            if norm:
                out.setdefault(str(iid), []).extend(norm)
    except Exception:
        pass  # 台账读取失败降级为无停用扣减，不影响其余统计
    return {k: v for k, v in out.items() if k in mapping}


@app.route('/api/dashboard/sla/summary', methods=['GET'])
def api_dashboard_sla_summary():
    """在线率汇总：整体 + 各实例 + 数据不足清单（仅可见数据源）。"""
    try:
        from_ts, to_ts = _sla_request_range()
        _user, mapping = _sla_visible_instances()
        iids = _sla_filter_iids(mapping, request.args.get('group'))
        from modules.monitor.sla_metrics import build_sla_report
        report = build_sla_report(from_ts, to_ts, iids=iids, instances=mapping,
                                  disabled_intervals=_sla_disabled_intervals(
                                      mapping, from_ts, to_ts))
        report['generated_at'] = datetime.datetime.now().isoformat()
        return jsonify({'ok': True, **report})
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:300]}), 500


@app.route('/api/dashboard/sla/downtime', methods=['GET'])
def api_dashboard_sla_downtime():
    """宕机记录：iid 下钻需通过 assert_visible，越权返回 403。"""
    try:
        from_ts, to_ts = _sla_request_range()
        from modules.access import assert_visible
        user, mapping = _sla_visible_instances()
        iid = (request.args.get('iid') or '').strip()
        if iid:
            ok, err = assert_visible(user, 'instance', iid)
            if not ok:
                return jsonify({'ok': False, **err}), 403
            if iid not in mapping:
                return jsonify({'ok': False, 'error': '资源不存在或无权访问'}), 403
            iids = [iid]
        else:
            iids = _sla_filter_iids(mapping, request.args.get('group'))
        from modules.monitor.sla_metrics import build_sla_report
        report = build_sla_report(from_ts, to_ts, iids=iids, instances=mapping,
                                  disabled_intervals=_sla_disabled_intervals(
                                      mapping, from_ts, to_ts))
        return jsonify({'ok': True, 'from': from_ts, 'to': to_ts,
                        'downtimes': report['downtimes'],
                        'total': len(report['downtimes'])})
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:300]}), 500


def _sla_ts_text(ts):
    if ts is None:
        return ''
    try:
        return datetime.datetime.fromtimestamp(float(ts)).strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError, OSError, OverflowError):
        return str(ts)


def _sla_mapped_group(group_raw):
    """把请求里的分组参数映射为英文 code（兼容老链接中文分组名）；空值返回 ''。"""
    group = (group_raw or '').strip()
    if not group or group in ('__all__', 'all'):
        return ''
    try:
        from modules.pro.instance_manager import LEGACY_GROUP_MAP
        group = LEGACY_GROUP_MAP.get(group, group)
    except Exception:
        group = {'生产': 'production', '测试': 'test',
                 '开发': 'development', 'default': 'development'}.get(group, group)
    return group


def _sla_file_group_code(group_raw):
    """HTML 导出文件名里的分组段：ALL / PROD / TEST / DEV / 自定义分组大写。"""
    group = _sla_mapped_group(group_raw)
    if not group:
        return 'ALL'
    return {'production': 'PROD', 'test': 'TEST',
            'development': 'DEV'}.get(group, group.upper())


def _sla_html_context(report, group_raw):
    """构建 render_sla_html 所需的 (meta 片段)：labels / group_labels / scope_label。

    HTML 导出与 /report/sla 报告页共用，保证两种输出文案与数据口径完全一致。
    """
    from i18n import get_lang
    T = lambda k, default=None: _t(k, default=default)
    group_code = _sla_mapped_group(group_raw)
    group_labels = {}
    for code in ('production', 'test', 'development'):
        group_labels[code] = T('webui.group.%s' % code, default=code)
    for r in report['instances']:
        gc = r.get('group')
        if gc and gc not in group_labels:
            group_labels[gc] = T('webui.group.%s' % gc, default=gc)
    if group_code:
        scope_label = group_labels.get(group_code) or group_code
    else:
        scope_label = T('sla.filter_group', default='全部分组')
    labels = {
        'title': T('webui.sla_title', default='在线率报表（SLA）'),
        'title_report': T('sla.html.title_report',
                          default='数据库运行可用性分析报告'),
        'title_sub_en': T('sla.html.title_sub_en',
                          default='Database Availability Report'),
        'logo_subtitle': T('webui.logo_subtitle',
                           default='基于 AI 的智能数据库巡检平台'),
        'version_label': T('sla.html.version_label', default='平台版本'),
        'range_label': T('sla.html.range_label', default='统计起止时间'),
        'generated': T('sla.export.generated', default='生成时间'),
        'scope_label': T('sla.html.scope_label', default='统计分组'),
        'card_overall': T('sla.card_overall', default='整体在线率'),
        'card_instances': T('sla.card_instances', default='受监控实例'),
        'card_downtime': T('sla.card_downtime', default='累计宕机次数'),
        'card_unavailable': T('sla.card_unavailable', default='累计不可用时长'),
        'card_maintenance': T('sla.card_maintenance', default='计划内维护'),
        'kpi_overall_sub': T('sla.html.kpi_overall_sub',
                             default='有效监控 {eff} 分钟 · 排除监控异常 {mon} 分钟 · 停用排除 {dis} 分钟'),
        'kpi_instances_sub': T('sla.html.kpi_instances_sub',
                               default='{n} 个数据不足'),
        'kpi_downtime_sub': T('sla.html.kpi_downtime_sub',
                              default='累计不可用 {down} 分钟'),
        'kpi_down_sub': T('sla.html.kpi_down_sub',
                          default='采样空洞排除 {unk} 分钟'),
        'kpi_maint_sub': T('sla.html.kpi_maint_sub',
                           default='排除 {m} 分钟 · 累计 {total} 分钟'),
        'chart_title': T('sla.chart_title', default='各实例在线率'),
        'table_instance': T('sla.table_instance', default='实例明细'),
        'table_downtime': T('sla.table_downtime', default='宕机记录'),
        'col_instance': T('sla.export.col.instance', '实例'),
        'col_group': T('sla.export.col.group', '分组'),
        'col_sla': T('sla.export.col.sla', '在线率(%)'),
        'col_effective': T('sla.export.col.effective', '有效监控(分钟)'),
        'col_down': T('sla.export.col.down', '不可用(分钟)'),
        'col_monitor': T('sla.export.col.monitor', '监控异常(分钟)'),
        'col_unknown': T('sla.export.col.unknown', '采样空洞(分钟)'),
        'col_count': T('sla.export.col.count', '宕机次数'),
        'col_maintenance': T('sla.export.col.maintenance', '计划内维护(分钟)'),
        'col_maint_count': T('sla.export.col.maint_count', '维护次数'),
        'col_maint_total': T('sla.export.col.maint_total', '累计维护时长(分钟)'),
        'col_status': T('sla.export.col.status', '数据状态'),
        'col_down_at': T('sla.export.col.down_at', '宕机时间'),
        'col_recover_at': T('sla.export.col.recover_at', '恢复时间'),
        'col_duration': T('sla.export.col.duration', '不可用时长(分钟)'),
        'col_reason': T('sla.export.col.reason', '原因码'),
        'col_ongoing': T('sla.export.col.ongoing', '是否恢复'),
        'status_ok': T('sla.status_ok', default='正常'),
        'status_insufficient': T('sla.status_insufficient', default='数据不足'),
        'no_data': T('sla.no_data', default='暂无在线率数据，请先启动监控采集。'),
        'no_downtime': T('sla.no_downtime', default='指定时间范围内没有宕机记录。'),
        'insufficient_tip': T('sla.insufficient_tip',
                              default='部分实例无升级前的历史分类数据，未计入整体在线率（升级后开始累计）。'),
        'coverage_tip': T('sla.html.coverage_tip', default=(
            '数据覆盖不足：累计有效监控时长仅为查询周期的 {cov}%，统计结果可能受'
            '监控采集中断或实例长期离线影响，请结合业务确认后再做结论。')),
        'maint_tip': T('sla.html.maint_tip', default=(
            '计划内维护时段已从在线率统计中排除：排除 {m} 分钟 · 维护 {n} 次 · '
            '累计维护时长 {total} 分钟（维护中的宕机不计为故障）。')),
        'disabled_tip': T('sla.html.disabled_tip', default=(
            '数据源「停用」时段已从在线率统计中排除：排除 {dis} 分钟（停用期间'
            '不产生宕机判定，整周期停用显示 N/A）。')),
        'sort_asc': T('sla.sort_asc', default='↑ 低 → 高'),
        'sort_desc': T('sla.sort_desc', default='↓ 高 → 低'),
        'filter_group': T('sla.filter_group', default='全部分组'),
        'ongoing': T('sla.export.ongoing', default='进行中'),
        'recovered': T('sla.export.recovered', default='已恢复'),
        'method_title': T('sla.html.method_title', default='统计口径说明'),
        'method_note': T('sla.html.method_note', default=(
            '统计以 1 分钟为粒度：有效监控时长 = 正常 + 不可用分钟数；监控异常'
            '（MONITOR）与采样空洞分钟数一律排除，不进分母。数据源「停用」期间'
            '（含与计划内维护重叠时段，重叠部分只扣一次）不计入有效监控时长，'
            '也不计入宕机；停用前的真实故障记录原样保留，不追溯修改。单实例'
            '在线率 = （有效时长 − 不可用时长）÷ 有效时长；整体在线率 = 1 − '
            'Σ不可用时长 ÷ Σ有效时长，按累计时长加权，而非各实例百分比求平均。'
            '整周期停用的实例显示 N/A（不计 0% 或 100%），且不参与整体汇总。'
            '实例按首末心跳截断，统计周期不代表全周期都在监控，实际覆盖以各'
            '实例有效监控时长为准。')),
        'gap_note': T('sla.html.gap_note', default=(
            '数据不足的实例（无有效分类监控数据）不计入整体在线率，也不做 100% '
            '估计；监控异常与采样空洞按排除处理，不认定为正常在线。本报告为导出'
            '时刻的静态数据快照，不随平台实时数据变化。')),
        'print_btn': T('sla.html.print_btn', default='打印 / 另存为 PDF'),
        'print_hint': T('sla.html.print_hint', default=(
            '打印提示：浏览器默认页眉页脚（网页标题、访问 IP、URL、请求参数）'
            '由浏览器打印设置控制，代码无法强制关闭。如需隐藏：打印对话框 → '
            '更多设置 → 取消勾选「页眉和页脚」；报告自身的页眉页脚仍每页显示，'
            '页码由浏览器默认页脚提供。')),
        'search_ph': T('sla.html.search_ph', default='搜索实例名称…'),
        'footer_static': T('sla.html.footer_static',
                           default='静态数据快照 · 可离线打开 · 无需登录平台'),
        # — 企业级报告模板：五章节标题 / 环境汇总表 / 品牌字段标签 —
        'sec1_title': T('sla.html.sec1_title', default='一、数据库运行情况概览'),
        'sec2_title': T('sla.html.sec2_title', default='二、各环境可用性统计'),
        'sec3_title': T('sla.html.sec3_title', default='三、数据库异常事件分析'),
        'sec4_title': T('sla.html.sec4_title', default='四、数据库实例运行明细'),
        'sec5_title': T('sla.html.sec5_title', default='五、统计口径及数据质量说明'),
        'env_col_group': T('sla.html.env_col_group', default='环境/分组'),
        'env_col_instances': T('sla.html.env_col_instances', default='实例数'),
        'env_col_effective': T('sla.html.env_col_effective', default='有效监控时长'),
        'env_col_down': T('sla.html.env_col_down', default='不可用时长'),
        'env_col_sla': T('sla.html.env_col_sla', default='加权在线率'),
        'report_no_label': T('sla.html.report_no_label', default='报告编号'),
        'edition_label': T('sla.html.edition_label', default='版本类型'),
        'prepared_by_label': T('sla.html.prepared_by_label', default='编制人员'),
        'reviewed_by_label': T('sla.html.reviewed_by_label', default='审核人员'),
    }
    return {
        'labels': labels,
        'group_labels': group_labels,
        'scope_label': scope_label,
        'lang': get_lang(),
    }


def _sla_export_mode_override():
    """解析导出请求里的临时模板模式参数 ``mode``。

    返回 ``(mode, None)`` 或 ``(None, 错误消息)``：
    - 未传 mode → (None, None)，走全局已保存配置；
    - mode 合法（standard/enterprise/original）→ 仅覆盖本次导出的渲染模式，
      不写回全局配置（导出窗口里临时切换模板模式用）；
    - mode 非法 → (None, 错误消息)，调用方返回 400。
    """
    from modules.monitor.report_template import TEMPLATE_MODES
    mode = (request.args.get('mode') or '').strip().lower()
    if not mode:
        return None, None
    if mode not in TEMPLATE_MODES:
        return None, 'mode 仅支持 %s' % '、'.join(TEMPLATE_MODES)
    return mode, None


def _sla_render_cfg(mode_override=None):
    """组装 build_render_meta 用配置：SLA 报告类型配置 + 本次导出的临时模式覆盖。

    基础配置取 sla 报告类型（全局品牌配置 + reports.sla 独立覆盖），与报告
    模板配置页的 SLA 类型口径一致。mode_override 非空时仅改内存中的 cfg
    （不落盘），全局报告模板配置保持不变——导出窗口的临时模式选择只影响
    当前报告。

    临时模式与全局模式不同时，同步按该模式的品牌预设重置 9 项开关（口径与
    前端 rtApplyModePreset 一致）：报告模板页保存的开关属于它自己那个模式，
    不能残留到别的模式，否则会出现「标准报告版仍有企业 Logo」「原始品牌版
    企业 Logo 与平台 Logo 双重展示」。临时模式与全局模式相同时保留用户在该
    模式下的自定义开关。
    """
    from modules.monitor import report_template as rt
    cfg = rt.get_config('sla')  # SLA 报告类型：全局品牌 + reports.sla 独立覆盖
    if mode_override:
        if mode_override != cfg.get('mode'):
            cfg['brand'] = rt.preset_brand_for_mode(
                mode_override, cfg, rt.load_logo_data_uri())
        cfg['mode'] = mode_override
    return cfg


@app.route('/report/sla', methods=['GET'])
def report_sla_page():
    """SLA 在线率专业报告页（浏览器打开并打印/另存为 PDF）。

    与 HTML 导出（/api/dashboard/sla/export?format=html）共用同一套数据
    逻辑与渲染器，但以内联方式渲染（非附件下载）：URL 不再是 about:blank，
    浏览器打印页眉只显示本路径；携带 ``autoPrint=1`` 时页面加载完成后
    自动唤起打印对话框。可选 ``mode`` 参数临时覆盖模板模式（不写全局配置）。
    """
    try:
        mode_override, mode_err = _sla_export_mode_override()
        if mode_err:
            return jsonify({'ok': False, 'error': mode_err}), 400
        from_ts, to_ts = _sla_request_range()
        _user, mapping = _sla_visible_instances()
        iids = _sla_filter_iids(mapping, request.args.get('group'))
        from modules.monitor.sla_metrics import build_sla_report
        report = build_sla_report(from_ts, to_ts, iids=iids, instances=mapping,
                                  disabled_intervals=_sla_disabled_intervals(
                                      mapping, from_ts, to_ts))
        generated = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        ctx = _sla_html_context(report, request.args.get('group'))
        from modules.monitor.sla_html_report import render_sla_html
        # 报告模板配置（全局公共）：模式/品牌开关/企业字段/Logo data URI；
        # mode 参数仅覆盖本次渲染，不修改已保存的全局配置
        from modules.monitor.report_template import build_render_meta
        tpl_meta = build_render_meta(report, from_ts, to_ts,
                                     group_label=ctx['scope_label'],
                                     cfg=_sla_render_cfg(mode_override))
        html_body = render_sla_html(report, {
            'from_ts': from_ts, 'to_ts': to_ts,
            'generated': generated,
            'scope_label': ctx['scope_label'],
            'group_labels': ctx['group_labels'],
            'version': __version__, 'edition': EDITION,
            'lang': ctx['lang'],
            'labels': ctx['labels'],
            'mode': tpl_meta['mode'],
            'brand': tpl_meta['brand'],
            'enterprise': tpl_meta['enterprise'],
            'logo_data_uri': tpl_meta['logo_data_uri'],
        })
        resp = Response(html_body.encode('utf-8'), mimetype='text/html')
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)[:300]}), 500


@app.route('/api/dashboard/sla/export', methods=['GET'])
def api_dashboard_sla_export():
    """导出 SLA 报表：xlsx（三 sheet）、csv（三段式，带 BOM）
    或 html（独立离线可视化报告，单文件自包含）。"""
    try:
        fmt = (request.args.get('format') or 'xlsx').lower()
        if fmt not in ('xlsx', 'csv', 'html'):
            return jsonify({'ok': False, 'error': 'format 仅支持 xlsx、csv 或 html'}), 400
        # 临时模板模式（可选）：仅影响本次导出的报告渲染，不写全局配置
        mode_override, mode_err = _sla_export_mode_override()
        if mode_err:
            return jsonify({'ok': False, 'error': mode_err}), 400
        from_ts, to_ts = _sla_request_range()
        _user, mapping = _sla_visible_instances()
        iids = _sla_filter_iids(mapping, request.args.get('group'))
        from modules.monitor.sla_metrics import build_sla_report
        report = build_sla_report(from_ts, to_ts, iids=iids, instances=mapping,
                                  disabled_intervals=_sla_disabled_intervals(
                                      mapping, from_ts, to_ts))
        ov = report['overall']
        generated = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        T = lambda k, default=None: _t(k, default=default)
        summary_rows = [
            (T('sla.export.range', '统计范围'),
             '%s ~ %s' % (_sla_ts_text(from_ts), _sla_ts_text(to_ts))),
            (T('sla.export.instances', '受监控实例数'), ov['instance_count']),
            (T('sla.export.overall', '整体在线率(%)'), ov['sla_pct']),
            (T('sla.export.effective', '累计有效监控(分钟)'), ov['effective_minutes']),
            (T('sla.export.down', '累计不可用(分钟)'), ov['down_minutes']),
            (T('sla.export.monitor', '监控异常排除(分钟)'), ov['monitor_minutes']),
            (T('sla.export.unknown', '采样空洞排除(分钟)'), ov['unknown_minutes']),
            (T('sla.export.maintenance_minutes', '计划内维护排除(分钟)'),
             ov.get('maintenance_minutes', 0)),
            (T('sla.export.maintenance_count', '计划内维护次数'),
             ov.get('maintenance_count', 0)),
            (T('sla.export.maintenance_total', '累计维护时长(分钟)'),
             ov.get('maintenance_total_minutes', 0)),
            (T('sla.export.downtime_count', '累计宕机次数'), ov['downtime_count']),
            (T('sla.export.insufficient', '数据不足实例数'), ov['insufficient_count']),
            (T('sla.export.generated', '生成时间'), generated),
        ]
        inst_header = [
            T('sla.export.col.instance', '实例'), T('sla.export.col.group', '分组'),
            T('sla.export.col.dbtype', '库型'), T('sla.export.col.sla', '在线率(%)'),
            T('sla.export.col.effective', '有效监控(分钟)'),
            T('sla.export.col.down', '不可用(分钟)'),
            T('sla.export.col.monitor', '监控异常(分钟)'),
            T('sla.export.col.unknown', '采样空洞(分钟)'),
            T('sla.export.col.count', '宕机次数'),
            T('sla.export.col.maintenance', '计划内维护(分钟)'),
            T('sla.export.col.maint_count', '维护次数'),
            T('sla.export.col.maint_total', '累计维护时长(分钟)'),
            T('sla.export.col.status', '数据状态'),
        ]
        inst_rows = []
        for r in report['instances']:
            inst_rows.append([
                r['name'], r['group'], r['db_type'], r['sla_pct'],
                r['effective_minutes'], r['down_minutes'], r['monitor_minutes'],
                r['unknown_minutes'], r['downtime_count'],
                r.get('maintenance_minutes', 0), r.get('maintenance_count', 0),
                r.get('maintenance_total_minutes', 0),
                T('sla.export.insufficient_short', '数据不足') if r['insufficient']
                else T('sla.export.ok_short', '正常'),
            ])
        down_header = [
            T('sla.export.col.instance', '实例'), T('sla.export.col.group', '分组'),
            T('sla.export.col.down_at', '宕机时间'),
            T('sla.export.col.recover_at', '恢复时间'),
            T('sla.export.col.duration', '不可用时长(分钟)'),
            T('sla.export.col.reason', '原因码'),
            T('sla.export.col.ongoing', '是否恢复'),
        ]
        down_rows = [[
            d['name'], d['group'], _sla_ts_text(d['down_ts']),
            _sla_ts_text(d['recover_ts']), d['duration_minutes'],
            d['reason_code'],
            T('sla.export.ongoing', '进行中') if d['ongoing']
            else T('sla.export.recovered', '已恢复'),
        ] for d in report['downtimes']]

        if fmt == 'html':
            # 独立 HTML 报告：复用同一次 build_sla_report 结果，保证与
            # xlsx/csv 数据一致；渲染为自包含单文件（内嵌 CSS/JS/数据）。
            # 文案/分组/范围与 /report/sla 报告页共用 _sla_html_context；
            # 模板模式/品牌开关/企业字段来自全局报告模板配置。
            from modules.monitor.sla_html_report import render_sla_html
            from modules.monitor.report_template import (
                build_render_meta, build_file_name, DEFAULT_FILE_NAME_PREFIX)
            ctx = _sla_html_context(report, request.args.get('group'))
            # mode 参数仅覆盖本次导出的模板模式；未传时走全局已保存配置
            tpl_meta = build_render_meta(report, from_ts, to_ts,
                                         group_label=ctx['scope_label'],
                                         cfg=_sla_render_cfg(mode_override))
            html_body = render_sla_html(report, {
                'from_ts': from_ts, 'to_ts': to_ts,
                'generated': generated,
                'scope_label': ctx['scope_label'],
                'group_labels': ctx['group_labels'],
                'version': __version__, 'edition': EDITION,
                'lang': ctx['lang'],
                'labels': ctx['labels'],
                'mode': tpl_meta['mode'],
                'brand': tpl_meta['brand'],
                'enterprise': tpl_meta['enterprise'],
                'logo_data_uri': tpl_meta['logo_data_uri'],
            })
            # 默认文件名：数据库运行可用性分析报告_ALL_20261110_20261210.html
            # （标准模式不含 RaccoonX 前缀；企业配置了报告标题则用其作前缀）
            group_code = _sla_file_group_code(request.args.get('group'))
            prefix = (tpl_meta['enterprise'].get('report_title') or '').strip() \
                or DEFAULT_FILE_NAME_PREFIX
            fname = build_file_name(prefix, group_code, from_ts, to_ts) + '.html'
            resp = Response(html_body.encode('utf-8'), mimetype='text/html')
            # WSGI/HTTP 响应头值须 latin-1 可编码（Werkzeug 写 header 时按
            # latin-1 编码，非 latin-1 字符会抛 UnicodeEncodeError）。默认
            # 文件名含中文，直接赋值会导致导出 500/超时。把 UTF-8 文件名
            # 转成「字节=字符」的 latin-1 串（线上字节仍是 UTF-8），前端
            # slaExportDecodeName 以 decodeURIComponent(escape(...)) 还原。
            fname_header = fname.encode('utf-8').decode('latin-1')
            resp.headers['Content-Disposition'] = \
                'attachment; filename="%s"' % fname_header
            return resp

        if fmt == 'xlsx':
            from openpyxl import Workbook
            from openpyxl.styles import Font
            wb = Workbook()
            ws = wb.active
            ws.title = T('sla.export.sheet_summary', '整体汇总')
            ws.append([T('sla.export.col.item', '项目'), T('sla.export.col.value', '值')])
            for row in summary_rows:
                ws.append(list(row))
            ws2 = wb.create_sheet(T('sla.export.sheet_instances', '实例在线率'))
            ws2.append(inst_header)
            for row in inst_rows:
                ws2.append(row)
            ws3 = wb.create_sheet(T('sla.export.sheet_downtime', '宕机记录'))
            ws3.append(down_header)
            for row in down_rows:
                ws3.append(row)
            for sheet in (ws, ws2, ws3):
                for cell in sheet[1]:
                    cell.font = Font(bold=True)
                sheet.freeze_panes = 'A2'
            buf = io.BytesIO()
            wb.save(buf)
            body = buf.getvalue()
            mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            import csv
            sio = io.StringIO()
            sio.write('\ufeff')
            w = csv.writer(sio)
            w.writerow([T('sla.export.sheet_summary', '整体汇总')])
            for row in summary_rows:
                w.writerow(list(row))
            w.writerow([])
            w.writerow([T('sla.export.sheet_instances', '实例在线率')])
            w.writerow(inst_header)
            w.writerows(inst_rows)
            w.writerow([])
            w.writerow([T('sla.export.sheet_downtime', '宕机记录')])
            w.writerow(down_header)
            w.writerows(down_rows)
            body = sio.getvalue().encode('utf-8')
            mime = 'text/csv; charset=utf-8'

        fname = 'raccoonx-sla-%s.%s' % (
            datetime.datetime.now().strftime('%Y%m%d-%H%M%S'), fmt)
        resp = Response(body, mimetype=mime)
        resp.headers['Content-Disposition'] = 'attachment; filename="%s"' % fname
        return resp
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)[:300]}), 500


# ── 报告模板配置 API（全局公共，企业级报告模板及品牌自定义）──────

@app.route('/api/report/template', methods=['GET'])
def api_get_report_template():
    """获取报告模板配置（全局公共；所有登录用户可读，用于预览）。"""
    try:
        from modules.monitor.report_template import (
            get_config, TEMPLATE_MODES, BRAND_TOGGLES, REPORT_TYPES)
        report_type = (request.args.get('report_type') or '').strip()
        if report_type and report_type not in REPORT_TYPES:
            return jsonify({'success': False,
                            'message': 'report_type 仅支持 %s'
                                       % '、'.join(REPORT_TYPES)}), 400
        cfg = get_config(report_type or None)
        return jsonify({'success': True, 'data': {
            'config': cfg,
            'modes': [{'key': k, 'label': v} for k, v in TEMPLATE_MODES.items()],
            'brand_toggles': list(BRAND_TOGGLES.keys()),
            'report_types': [{'key': k, 'label': v}
                             for k, v in REPORT_TYPES.items()],
        }})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/report/template', methods=['POST'])
def api_save_report_template():
    """保存报告模板配置（写操作仅管理员）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能修改全局报告模板配置'}), 403
        from modules.monitor.report_template import save_config, REPORT_TYPES
        d = request.json or {}
        report_type = (d.get('report_type') or '').strip()
        if report_type and report_type not in REPORT_TYPES:
            return jsonify({'success': False,
                            'message': 'report_type 仅支持 %s'
                                       % '、'.join(REPORT_TYPES)}), 400
        node = save_config(d, report_type or None)
        if node is None:
            return jsonify({'success': False, 'message': '报告模板配置保存失败'}), 400
        return jsonify({'success': True, 'message': '报告模板配置已保存',
                        'data': node})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/report/template/reset', methods=['POST'])
def api_reset_report_template():
    """恢复默认报告模板配置（写操作仅管理员）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能修改全局报告模板配置'}), 403
        from modules.monitor.report_template import reset_config, REPORT_TYPES
        d = request.get_json(silent=True) or {}
        report_type = (d.get('report_type') or '').strip()
        if report_type and report_type not in REPORT_TYPES:
            return jsonify({'success': False,
                            'message': 'report_type 仅支持 %s'
                                       % '、'.join(REPORT_TYPES)}), 400
        cfg = reset_config(report_type or None)
        return jsonify({'success': True, 'message': '已恢复默认报告模板配置',
                        'data': cfg})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/report/template/logo', methods=['POST'])
def api_upload_report_logo():
    """上传企业 Logo（写操作仅管理员；类型/大小校验 + SVG 净化）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能上传企业 Logo'}), 403
        from modules.monitor.report_template import save_logo, load_logo_data_uri
        f = request.files.get('logo') or request.files.get('file')
        if f is None or not f.filename:
            return jsonify({'success': False, 'message': '未选择 Logo 文件'})
        content = f.read()
        ok, msg = save_logo(content, f.mimetype)
        if not ok:
            return jsonify({'success': False, 'message': msg}), 400
        return jsonify({'success': True, 'message': msg,
                        'data': {'logo_data_uri': load_logo_data_uri()}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/report/template/logo', methods=['DELETE'])
def api_delete_report_logo():
    """删除企业 Logo（写操作仅管理员）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能删除企业 Logo'}), 403
        from modules.monitor.report_template import delete_logo
        delete_logo()
        return jsonify({'success': True, 'message': '企业 Logo 已删除'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/report/template/logo/file', methods=['GET'])
def api_get_report_logo_file():
    """读取已存企业 Logo 原始文件（用于界面预览；内嵌报告时转 data URI）。"""
    try:
        from modules.monitor.report_template import load_logo_data_uri
        uri = load_logo_data_uri()
        if not uri:
            return jsonify({'success': False, 'message': '尚未上传企业 Logo'})
        return jsonify({'success': True, 'data': {'logo_data_uri': uri}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


# ── 监控大屏企业 Logo（与报告模板 Logo 相互独立，见 screen_logo 模块）──

@app.route('/api/screen/logo', methods=['POST'])
def api_upload_screen_logo():
    """上传监控大屏企业 Logo（写操作仅管理员；类型/大小/尺寸校验）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能上传大屏企业 Logo'}), 403
        from modules.monitor.screen_logo import save_logo, load_logo_data_uri
        f = request.files.get('logo') or request.files.get('file')
        if f is None or not f.filename:
            return jsonify({'success': False, 'message': '未选择 Logo 文件'})
        content = f.read()
        ok, msg = save_logo(content, f.mimetype)
        if not ok:
            return jsonify({'success': False, 'message': msg}), 400
        return jsonify({'success': True, 'message': msg,
                        'data': {'logo_data_uri': load_logo_data_uri()}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/screen/logo', methods=['DELETE'])
def api_delete_screen_logo():
    """删除监控大屏企业 Logo（写操作仅管理员；不影响报告模板 Logo）。"""
    try:
        if not session.get("is_admin", False):
            return jsonify({'success': False,
                            'message': '只有管理员才能删除大屏企业 Logo'}), 403
        from modules.monitor.screen_logo import delete_logo
        delete_logo()
        return jsonify({'success': True, 'message': '大屏企业 Logo 已删除'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/screen/logo/file', methods=['GET'])
def api_get_screen_logo_file():
    """读取大屏企业 Logo（界面渲染用；不存在时返回 exists=False，不报错）。"""
    try:
        from modules.monitor.screen_logo import (load_logo_data_uri,
                                                 get_logo_info)
        info = get_logo_info()
        return jsonify({'success': True, 'data': {
            'exists': info['exists'],
            'type': info['type'],
            'size': info['size'],
            'logo_data_uri': load_logo_data_uri(),
        }})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/report/template/preview', methods=['GET', 'POST'])
def api_preview_report_template():
    """报告模板实时预览：按当前配置渲染一份示例 HTML 报告。

    GET 用已保存配置；POST 用请求体里的表单草稿（不落盘），让「实时预览」
    真正跟随未保存的修改。预览使用示例数据（不读取真实监控数据），只反映
    模板/品牌样式效果；真实导出走 /report/sla 或导出接口。
    """
    try:
        from modules.monitor.report_template import (
            get_config, merge_preview_config, build_render_meta, REPORT_TYPES)
        from modules.monitor.sla_html_report import render_sla_html
        draft = request.get_json(silent=True) if request.method == 'POST' else None
        # 报告类型（可选）：POST 草稿体或 GET 查询参数；决定预览继承哪套
        # 独立配置（全局品牌 + 类型独立覆盖），未传时按缺省类型处理
        report_type = None
        if isinstance(draft, dict):
            report_type = (draft.get('report_type') or '').strip()
        if not report_type:
            report_type = (request.args.get('report_type') or '').strip()
        if report_type and report_type not in REPORT_TYPES:
            return jsonify({'ok': False,
                            'error': 'report_type 仅支持 %s'
                                     % '、'.join(REPORT_TYPES)}), 400
        cfg = (merge_preview_config(draft, report_type or None) if draft
               else get_config(report_type or None))
        # 示例数据中的展示名也要跟随界面语言，避免非中文界面出现中文残留
        _demo_prod = _t('webui.rt.demo_instance_prod', default='生产实例-示例')
        _demo_test = _t('webui.rt.demo_instance_test', default='测试实例-示例')
        _all_groups = _t('sla.filter_group', default='全部分组')
        # 示例数据：与真实导出同构，保证预览即所得
        report = {
            'overall': {'sla_pct': 99.95, 'instance_count': 2, 'insufficient_count': 0,
                        'downtime_count': 1, 'down_minutes': 12,
                        'effective_minutes': 43200, 'monitor_minutes': 30,
                        'unknown_minutes': 60},
            'instances': [
                {'iid': 'demo-prod', 'name': _demo_prod, 'group': 'production',
                 'db_type': 'MySQL', 'sla_pct': 99.98, 'effective_minutes': 43200,
                 'down_minutes': 5, 'monitor_minutes': 10, 'unknown_minutes': 0,
                 'downtime_count': 1, 'insufficient': False},
                {'iid': 'demo-test', 'name': _demo_test, 'group': 'test',
                 'db_type': 'PostgreSQL', 'sla_pct': 99.90, 'effective_minutes': 43200,
                 'down_minutes': 7, 'monitor_minutes': 20, 'unknown_minutes': 60,
                 'downtime_count': 0, 'insufficient': False},
            ],
            'downtimes': [
                {'iid': 'demo-prod', 'name': _demo_prod, 'group': 'production',
                 'down_ts': 1765324800.0, 'recover_ts': 1765325100.0,
                 'duration_minutes': 5, 'reason_code': 'DOWN', 'ongoing': False},
            ],
        }
        import time as _time
        now = _time.time()
        tpl_meta = build_render_meta(report, now - 30 * 86400, now,
                                     group_label=_all_groups, cfg=cfg)
        from i18n import get_lang
        _ctx = _sla_html_context(report, '')
        labels = _ctx['labels']
        body = render_sla_html(report, {
            'from_ts': now - 30 * 86400, 'to_ts': now,
            'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'scope_label': _ctx['scope_label'],
            'group_labels': _ctx['group_labels'],
            'version': __version__, 'edition': EDITION,
            'lang': get_lang(),
            'labels': labels,
            'mode': tpl_meta['mode'],
            'brand': tpl_meta['brand'],
            'enterprise': tpl_meta['enterprise'],
            'logo_data_uri': tpl_meta['logo_data_uri'],
        })
        resp = Response(body.encode('utf-8'), mimetype='text/html')
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)[:300]}), 500


def _monitor_frame_label(iid, frame, im=None):
    """监控帧的展示名：优先帧内 label，缺失时按实例 id 回查真实名称。

    pending 占位帧 / 采集失败帧的 conn、slow 是空 dict，不带 label；
    若直接用 d.get('label', iid) 兜底，前端数据源下拉会显示裸 UUID。
    这里统一回查实例配置拼 name (host:port)，只有实例已删除等极端情况才退回 id。
    """
    label = (frame or {}).get('label')
    if isinstance(label, str) and label.strip():
        return label
    try:
        if im is None:
            from modules.pro.instance_manager import get_instance_manager
            im = get_instance_manager()
        inst = im.get_instance(iid, mask_password=False)
        if inst and inst.get('host'):
            return f"{inst.get('name', iid)} ({inst.get('host', '?')}:{inst.get('port', '?')})"
    except Exception:
        pass
    return iid


@app.route('/api/monitor/slow-queries', methods=['GET'])
def api_monitor_slow_queries():
    """获取各数据源慢查询数据"""
    try:
        from modules.monitor.engine import get_monitor_engine
        engine = get_monitor_engine()
        # range=5/15/30/60：按窗口起点基线求累计计数器的增量；
        # 不带 range 保持原口径（最新累计帧），供下拉框预填充等调用方使用。
        range_raw = request.args.get('range')
        window_minutes = None
        if range_raw not in (None, '', 'all'):
            try:
                window_minutes = max(1, min(int(range_raw), 1440))
            except (TypeError, ValueError):
                window_minutes = None
        data = (engine.get_slow_queries_window(window_minutes)
                if window_minutes else engine.get_slow_queries())
        try:
            from modules.pro.instance_manager import get_instance_manager
            _im = get_instance_manager()
        except Exception:
            _im = None
        # 转换为列表格式方便前端展示
        items = []
        if data:
            for iid, d in data.items():
                _label = _monitor_frame_label(iid, d, _im)
                for row in d.get('data', []):
                    items.append({
                        'instance_id': iid,
                        'source': _label,
                        'label': _label,
                        'db_type': d.get('db_type', ''),
                        'error': d.get('error'),
                        'ts': d.get('ts', 0),
                        **row,
                    })
        else:
            # 监控未启动/未采集：补占位项，使前端下拉框初始即可选全部数据源
            try:
                from modules.pro.instance_manager import get_instance_manager
                im = get_instance_manager()
                for inst in im.get_all_instances(mask_password=False):
                    if not inst.get('enabled', True):
                        continue
                    if not inst.get('host'):
                        continue
                    iid = inst.get('id')
                    label = f"{inst.get('name', iid)} ({inst.get('host', '?')}:{inst.get('port', '?')})"
                    items.append({
                        'instance_id': iid,
                        'source': label,
                        'label': label,
                        'db_type': inst.get('db_type', ''),
                        'error': None,
                        'ts': 0,
                        'data': [],
                    })
            except Exception:
                pass
        return jsonify({'ok': True, 'items': items,
                        'status': engine.get_status(),
                        'window_minutes': window_minutes})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/monitor/connections', methods=['GET'])
def api_monitor_connections():
    """获取各数据源连接数据"""
    try:
        from modules.monitor.engine import get_monitor_engine
        engine = get_monitor_engine()
        data = engine.get_connections()
        try:
            from modules.pro.instance_manager import get_instance_manager
            _im = get_instance_manager()
        except Exception:
            _im = None
        items = []
        if data:
            for iid, d in data.items():
                # pending 占位帧（ts=0、无错误、无会话数据）不代表有效数据源：
                # 让它进下拉只会让用户选到空结果，故跳过。带 error 的失败帧保留，
                # 其 label 由 _monitor_frame_label 正常兜底，用户仍能看到是哪台库。
                if (not d.get('ts', 0) and not d.get('error')
                        and not d.get('total', 0) and not d.get('data')):
                    continue
                _label = _monitor_frame_label(iid, d, _im)
                items.append({
                    'instance_id': iid,
                    'source': _label,
                    'label': _label,
                    'db_type': d.get('db_type', ''),
                    'error': d.get('error'),
                    'ts': d.get('ts', 0),
                    'total': d.get('total', 0),
                    'max_conn': d.get('max_conn', 0),
                    'max_connections': d.get('max_conn', 0),
                    'usage_pct': d.get('usage_pct', 0),
                    'connections': d.get('connections', {}),
                    'sessions': d.get('data', []),
                })
        else:
            # 监控未启动/未采集：补占位项，使前端下拉框初始即可选全部数据源
            try:
                from modules.pro.instance_manager import get_instance_manager
                im = get_instance_manager()
                for inst in im.get_all_instances(mask_password=False):
                    if not inst.get('enabled', True):
                        continue
                    if not inst.get('host'):
                        continue
                    iid = inst.get('id')
                    label = f"{inst.get('name', iid)} ({inst.get('host', '?')}:{inst.get('port', '?')})"
                    items.append({
                        'instance_id': iid,
                        'source': label,
                        'label': label,
                        'db_type': inst.get('db_type', ''),
                        'error': None,
                        'ts': 0,
                        'total': 0,
                        'max_conn': 0,
                        'max_connections': 0,
                        'usage_pct': 0,
                        'connections': {},
                        'sessions': [],
                    })
            except Exception:
                pass
        return jsonify({'ok': True, 'items': items, 'status': engine.get_status()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/monitor/coverage', methods=['GET'])
def api_monitor_coverage():
    """监控覆盖统计：数据源 × 采集状态的统一口径（慢查询 / 活跃连接共用）。

    返回汇总指标（总数 / 启用 / 应纳入采集 / 正常采集 / 采集异常 /
    暂不支持 / 等待首次采集 / 已停用 / 覆盖率）与每数据源明细。
    全部统计来自真实后端采集状态（统一采集器帧 + 维护状态），不是前端
    按「有慢查询记录的数据源」反推。实现见 modules/monitor/coverage.py。
    """
    try:
        from modules.monitor.coverage import collect_coverage_report
        report = collect_coverage_report()
        return jsonify({'ok': True, **report})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/monitor/history', methods=['GET'])
def api_monitor_history():
    """获取连接数历史记录（用于热力图）"""
    try:
        from modules.monitor.engine import get_monitor_engine
        engine = get_monitor_engine()
        raw_history = engine.get_conn_history()
        # 后端格式: [{ts, instances: [{id, label, total, max_conn, db_type}]}, ...]
        # 前端期望: [{source, history: [{timestamp, active, total, max_conn, db_type}]}, ...]
        if not raw_history:
            return jsonify({'ok': True, 'history': []})
        # 获取所有数据源（按最新快照的顺序）
        latest = raw_history[-1]
        source_order = []
        source_map = {}
        for inst in latest.get('instances', []):
            src = inst.get('label', inst.get('id', '?'))
            if src not in source_map:
                source_order.append(src)
                source_map[src] = {'db_type': inst.get('db_type', ''), 'max_conn': inst.get('max_conn', 0)}
        # 按数据源聚合
        result = []
        for src in source_order:
            hist_entries = []
            for snapshot in raw_history:
                ts = snapshot.get('ts', 0)
                # 在该时间戳找到对应数据源
                found = None
                for inst in snapshot.get('instances', []):
                    if inst.get('label', inst.get('id', '?')) == src:
                        found = inst
                        break
                if found:
                    total = found.get('total', 0)
                    hist_entries.append({
                        'timestamp': ts,
                        'active': total,
                        'total': total,
                        'max_conn': found.get('max_conn', 0),
                    })
                elif not found and hist_entries:
                    # 数据源已消失，补 null
                    hist_entries.append({'timestamp': ts, 'active': None, 'total': None, 'max_conn': 0})
            result.append({
                'source': src,
                'db_type': source_map[src]['db_type'],
                'history': hist_entries,
            })
        return jsonify({'ok': True, 'history': result})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/monitor/debug', methods=['GET'])
def api_monitor_debug():
    """调试：查看监控引擎内部原始数据"""
    try:
        from modules.monitor.engine import get_monitor_engine
        engine = get_monitor_engine()
        slow = engine.get_slow_queries()
        conn = engine.get_connections()
        status = engine.get_status()
        # 精简输出，只看关键字段
        slow_summary = {}
        for iid, d in slow.items():
            slow_summary[iid] = {
                'label': d.get('label'),
                'error': d.get('error'),
                'data_count': len(d.get('data', [])),
                'ts': d.get('ts', 0),
            }
        conn_summary = {}
        for iid, d in conn.items():
            conn_summary[iid] = {
                'label': d.get('label'),
                'error': d.get('error'),
                'total': d.get('total', 0),
                'max_conn': d.get('max_conn', 0),
                'data_count': len(d.get('data', [])),
            }
        return jsonify({'ok': True, 'status': status, 'slow': slow_summary, 'conn': conn_summary})
    except Exception as e:
        import traceback
        return jsonify({'ok': False, 'error': str(e), 'traceback': traceback.format_exc()})


@app.route('/api/monitor/config', methods=['POST'])
def api_monitor_config():
    """配置监控（启动/停止/修改间隔）"""
    try:
        from modules.monitor.engine import get_monitor_engine
        engine = get_monitor_engine()
        body = request.get_json() or {}
        action = body.get('action')
        if action == 'start':
            interval = body.get('interval')
            engine.start(interval=interval)
        elif action == 'stop':
            engine.stop()
        elif action == 'set_interval':
            interval = body.get('interval')
            if interval:
                engine.set_interval(int(interval))
        elif action == 'trigger':
            engine.trigger_collect()
        return jsonify({'ok': True, 'status': engine.get_status()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/monitor/privilege-guide', methods=['GET'])
def api_monitor_privilege_guide():
    """监控账号最小权限授权指南（只读参考数据，不连接数据库、不执行 SQL）"""
    try:
        db_type = request.args.get('db_type', '')
        from modules.monitor.privilege_guide import get_privilege_guide
        guide = get_privilege_guide(db_type)
        if guide is None:
            return jsonify({'ok': False, 'error': 'unsupported db_type: %s' % db_type})
        return jsonify({'ok': True, 'guide': guide})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


# ═══════════════════════════════════════════════════════════
#  监控规则管理 API（统一规则归集：只读查询/筛选/详情/导出）
# ═══════════════════════════════════════════════════════════

def _attachment_header(filename):
    """构造支持中文文件名的 Content-Disposition 头（RFC 5987）。"""
    from urllib.parse import quote
    ascii_name = filename.encode('ascii', 'ignore').decode() or 'export'
    return "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quote(filename))


@app.route('/api/monitor/rules', methods=['GET'])
@_ctx_require_permission('monitor-rules')
def api_monitor_rules():
    """监控规则清单：按数据库类型/分类/风险/状态/关键字组合筛选 + 分页。

    只读接口：不触发数据库采集任务，不连接被监控数据库。
    """
    try:
        from modules.monitor.rules_catalog import (
            get_rules_catalog, query_rules, get_db_type_options, RULE_CATEGORIES,
            EFFECT_STATES, EFFECT_LABELS, effect_state_counts)
        rules = get_rules_catalog()
        result = query_rules(
            rules,
            db_type=request.args.get('db_type', ''),
            category=request.args.get('category', ''),
            risk=request.args.get('risk', ''),
            enabled_state=request.args.get('enabled_state', ''),
            effect_state=request.args.get('effect_state', ''),
            q=request.args.get('q', ''),
            sort=request.args.get('sort', ''),
            desc=request.args.get('desc', '') in ('1', 'true', 'yes'),
            page=request.args.get('page', 1, type=int),
            page_size=request.args.get('page_size', 50, type=int))
        result['ok'] = True
        result['db_types'] = get_db_type_options()
        result['categories'] = [{'key': k, 'label': v} for k, v in RULE_CATEGORIES]
        # 生效状态：统计（全量，供页面顶部统计条）+ 筛选项元数据
        result['effect_counts'] = effect_state_counts(rules)
        result['effect_states'] = [{'key': k, 'label': EFFECT_LABELS.get(k, k)}
                                   for k in EFFECT_STATES]
        return jsonify(result)
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/monitor/rules/<path:uid>', methods=['GET'])
@_ctx_require_permission('monitor-rules')
def api_monitor_rule_detail(uid):
    """单条监控规则详情（含执行信息与规则说明）。"""
    try:
        from modules.monitor.rules_catalog import get_rule
        r = get_rule(uid)
        if r is None:
            return jsonify({'ok': False, 'error': 'rule not found: %s' % uid}), 404
        return jsonify({'ok': True, 'rule': r})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/monitor/rules/export', methods=['GET'])
@_ctx_require_permission('monitor-rules')
def api_monitor_rules_export():
    """监控规则导出：Excel(.xlsx) / JSON(.json)。

    scope: all（全部数据库）| db（当前数据库类型）| filtered（当前筛选结果）
           | category（当前规则分类）| selected（已勾选规则，ids 逗号分隔）
    导出跨分页取完整数据，与页面筛选口径一致。
    """
    try:
        from modules.monitor.rules_catalog import (
            get_rules_catalog, filter_rules, build_export_workbook,
            build_export_json, norm_db_type)
        fmt = (request.args.get('fmt') or 'xlsx').lower()
        scope = (request.args.get('scope') or 'filtered').lower()
        db_type = norm_db_type(request.args.get('db_type', '') or '')
        category = request.args.get('category', '') or ''
        risk = request.args.get('risk', '') or ''
        enabled_state = request.args.get('enabled_state', '') or ''
        effect_state = request.args.get('effect_state', '') or ''
        q = request.args.get('q', '') or ''
        all_rules = get_rules_catalog()

        if scope == 'selected':
            ids = [x.strip() for x in (request.args.get('ids') or '').split(',') if x.strip()]
            idset = set(ids)
            selected = [r for r in all_rules if r['uid'] in idset]
            if not selected:
                return jsonify({'ok': False, 'error': '未勾选任何规则'}), 400
            rules_out = selected
            scope_label = 'selected'
        elif scope == 'all':
            rules_out = all_rules
            scope_label = 'all'
        elif scope == 'db':
            if not db_type:
                return jsonify({'ok': False, 'error': 'scope=db 需要指定 db_type'}), 400
            rules_out = filter_rules(all_rules, db_type=db_type)
            scope_label = 'db'
        elif scope == 'category':
            if not category:
                return jsonify({'ok': False, 'error': 'scope=category 需要指定 category'}), 400
            rules_out = filter_rules(all_rules, category=category, db_type=db_type)
            scope_label = 'category'
        else:  # filtered
            rules_out = filter_rules(all_rules, db_type=db_type, category=category,
                                     risk=risk, enabled_state=enabled_state,
                                     effect_state=effect_state, q=q)
            scope_label = 'filtered'
        if not rules_out:
            return jsonify({'ok': False, 'error': '当前范围内没有可导出的规则'}), 400

        date_str = time.strftime('%Y%m%d')
        from flask import make_response
        if fmt == 'json':
            payload = build_export_json(rules_out, scope=scope_label,
                                        db_type=db_type, category=category)
            fname = ('RaccoonX_数据库监控规则清单_%s.json' % date_str) if scope_label == 'all' \
                else ('RaccoonX_%s监控规则清单_%s.json' % (db_type or 'Filtered', date_str))
            r = make_response(json.dumps(payload, ensure_ascii=False, indent=1), 200)
            r.headers['Content-Type'] = 'application/json; charset=utf-8'
            r.headers['Content-Disposition'] = _attachment_header(fname)
            return r

        bio = build_export_workbook(rules_out, all_databases=(scope_label == 'all'))
        fname = ('RaccoonX_数据库监控规则清单_%s.xlsx' % date_str) if scope_label == 'all' \
            else ('RaccoonX_%s监控规则清单_%s.xlsx' % (db_type or 'Filtered', date_str))
        from flask import send_file
        return send_file(bio, mimetype='application/vnd.openxmlformats-'
                         'officedocument.spreadsheetml.sheet',
                         as_attachment=True, download_name=fname)
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})

# ═══════════════════════════════════════════════════════════
#  AWR 报告分析 API
# ═══════════════════════════════════════════════════════════

@app.route('/api/awr/upload', methods=['POST'])
def api_awr_upload():
    """上传 AWR HTML 报告并解析"""
    try:
        if 'file' not in request.files:
            return jsonify({'ok': False, 'error': '未选择文件'})
        f = request.files['file']
        if not f.filename or f.filename == '':
            return jsonify({'ok': False, 'error': '未选择文件'})
        # 白名单校验
        if not (f.filename.lower().endswith('.html') or f.filename.lower().endswith('.htm')):
            return jsonify({'ok': False, 'error': '仅支持 .html/.htm 格式的 AWR 报告'})

        import tempfile, shutil
        awr_dir = str(paths.AWR_UPLOADS_DIR)
        os.makedirs(awr_dir, exist_ok=True)

        # 保存上传文件
        ext = '.htm' if f.filename.lower().endswith('.htm') else '.html'
        task_id = str(uuid.uuid4())[:8]
        saved_name = f'awr_{task_id}{ext}'
        saved_path = os.path.join(awr_dir, saved_name)
        f.save(saved_path)

        # 校验文件大小（50MB 限制）
        if os.path.getsize(saved_path) > 50 * 1024 * 1024:
            os.remove(saved_path)
            return jsonify({'ok': False, 'error': '文件大小超过 50MB 限制'})

        # 解析 AWR
        from modules.web.awr_parser import parse_awr_report
        awr_data = parse_awr_report(saved_path)

        meta = awr_data.get('metadata', {})
        # 统计解析到的章节
        chapters_found = []
        for key in ['load_profile', 'instance_efficiency', 'time_model', 'fg_wait_events',
                     'system_stats', 'latch_stats', 'file_io', 'sga_memory', 'top_sql',
                     'segment_stats', 'object_stats', 'sql_plan_changes', 'ash']:
            val = awr_data.get(key, {})
            has_data = False
            if isinstance(val, dict):
                for v in val.values():
                    if isinstance(v, list) and v:
                        has_data = True
                        break
                    if isinstance(v, dict) and v.get('rows'):
                        has_data = True
                        break
            elif isinstance(val, list) and val:
                has_data = True
            if has_data:
                chapters_found.append(key)

        return jsonify({
            'ok': True,
            'task_id': task_id,
            'filename': f.filename,
            'metadata': meta,
            'chapters_found': chapters_found,
            'chapter_count': len(chapters_found),
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)})


def _build_awr_ai_summary(awr_data, meta):
    """从 AWR 解析数据中构建 AI 诊断摘要（实现已抽至 awr_parser.build_awr_ai_summary，
    与 BIC-QA AWR 分析共用同一实现；保留此别名以兼容既有调用点）。"""
    from modules.web.awr_parser import build_awr_ai_summary
    return build_awr_ai_summary(awr_data, meta)


def _awr_report_steps():
    """AWR 报告生成步骤定义"""
    cfg = _load_ai_config()
    _online_on = cfg.get('online_enabled', False)
    ai_backend = cfg.get('online_backend', 'openai') if _online_on else cfg.get('backend', 'ollama')
    ai_on = ai_backend in ('ollama', 'openai')
    if ai_backend == 'openai' and not _online_on:
        ai_on = False
    steps = ['正在解析 AWR 数据...', '正在生成 Word 报告...', '正在打包下载文件...']
    if ai_on:
        steps.insert(1, 'AI 智能诊断中...')
    return steps


def _run_awr_report_task(report_task_id, awr_task_id):
    """AWR 报告生成的后台工作线程"""
    task = tasks.get(report_task_id)
    if not task:
        return
    steps = task['steps']
    awr_dir = str(paths.AWR_UPLOADS_DIR)
    import glob
    files = glob.glob(os.path.join(awr_dir, f'awr_{awr_task_id}.*'))
    if not files:
        task['status'] = 'error'
        task['error'] = 'AWR 文件不存在或已过期'
        return
    awr_file = files[0]

    try:
        # Step 1: 解析
        task['current_step'] = 0
        from modules.web.awr_parser import parse_awr_report
        awr_data = parse_awr_report(awr_file)

        # Step 2: AI 诊断（如有）
        if len(steps) > 3:
            task['current_step'] = 1
            try:
                meta = awr_data.get('metadata', {})
                ai_summary = _build_awr_ai_summary(awr_data, meta)
                ai_prompt = (
                    "你是一位 Oracle 数据库性能优化专家。请根据以下 AWR 报告关键指标，"
                    "给出具体的性能优化建议（按优先级排序，每条建议包含问题描述和具体操作）：\n\n"
                    f"{ai_summary}\n\n"
                    "请分析以上 AWR 数据，给出优化建议："
                )
                ai_result = _call_llm(ai_prompt, '你是 Oracle 数据库性能调优专家，擅长通过 AWR 报告分析数据库性能问题。')
                if ai_result and ai_result.strip():
                    awr_data['ai_diagnosis'] = ai_result.strip()
            except Exception:
                pass

        # Step 3: 生成 Word
        task['current_step'] = len(steps) - 2
        reports_dir = str(paths.REPORTS_DIR)
        os.makedirs(reports_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        meta = awr_data.get('metadata', {})
        db_name = meta.get('db_name', 'awr')
        snap = meta.get('snap_range', 'unknown')
        report_name = f'DBCheck_AWR_Analysis_{db_name}_{snap}_{timestamp}.docx'.replace('/', '_').replace(' ', '_')
        output_path = os.path.join(reports_dir, report_name)

        from modules.web.build_awr_word_report import build_awr_word_report
        result_path = build_awr_word_report(awr_data, output_path, source_filename=os.path.basename(awr_file))

        # Step 4: 完成
        task['current_step'] = len(steps) - 1
        task['status'] = 'done'
        task['report_file'] = result_path
        task['report_name'] = report_name
    except Exception as e:
        import traceback
        traceback.print_exc()
        task['status'] = 'error'
        task['error'] = str(e)


@app.route('/api/awr/report/<awr_task_id>', methods=['POST'])
def api_awr_generate_report(awr_task_id):
    """启动 AWR Word 报告异步生成任务，返回 report_task_id 供轮询"""
    try:
        awr_dir = str(paths.AWR_UPLOADS_DIR)
        import glob
        files = glob.glob(os.path.join(awr_dir, f'awr_{awr_task_id}.*'))
        if not files:
            return jsonify({'ok': False, 'error': 'AWR 文件不存在或已过期'})

        report_task_id = str(uuid.uuid4())
        steps = _awr_report_steps()
        tasks[report_task_id] = {
            'id': report_task_id,
            'type': 'awr_report',
            'status': 'running',
            'current_step': 0,
            'steps': steps,
            'started_at': datetime.datetime.now().isoformat(),
        }
        t = threading.Thread(target=_run_awr_report_task, args=(report_task_id, awr_task_id))
        t.daemon = True
        t.start()
        return jsonify({'ok': True, 'task_id': report_task_id, 'steps': steps})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/awr/report_status/<report_task_id>', methods=['GET'])
def api_awr_report_status(report_task_id):
    """查询 AWR 报告生成进度"""
    task = tasks.get(report_task_id)
    if not task:
        return jsonify({'ok': False, 'error': '任务不存在'}), 404
    return jsonify({
        'ok': True,
        'status': task.get('status', 'running'),
        'current_step': task.get('current_step', 0),
        'steps': task.get('steps', []),
        'report_file': task.get('report_file'),
        'report_name': task.get('report_name'),
        'error': task.get('error'),
    })


@app.route('/api/awr/status/<task_id>', methods=['GET'])
def api_awr_status(task_id):
    """查询 AWR 任务文件是否存在"""
    awr_dir = str(paths.AWR_UPLOADS_DIR)
    import glob
    files = glob.glob(os.path.join(awr_dir, f'awr_{task_id}.*'))
    if files:
        return jsonify({'ok': True, 'exists': True})
    return jsonify({'ok': True, 'exists': False})


@app.route('/api/rag/ollama-status', methods=['GET'])
def api_rag_ollama_status():
    """向后兼容：检查当前 Embedding 后端连接状态，同时返回 backend 类型"""
    mgr = _get_rag_manager()
    if mgr is None:
        return jsonify({'ok': False, 'error': 'RAG 模块未加载'})
    try:
        # 读取当前 backend 配置
        cfg_path = paths.DBC_CONFIG_PATH
        backend = 'ollama'
        try:
            with open(cfg_path, 'r', encoding='utf-8') as f:
                cfg = json.load(f).get('ai', {})
            backend = cfg.get('backend', 'ollama')
        except Exception:
            pass

        ok, msg = mgr.check_embedding_connection()
        import re
        result = {'ok': ok, 'backend': backend}
        if ok:
            m = re.search(r"模型: (.+?), 维度: (\d+)", msg)
            if m:
                result['model'] = m.group(1)
                result['dim'] = int(m.group(2))
            result['msg'] = msg
        else:
            result['error'] = msg
        return jsonify(result)
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


# ── Pro 专业版 API ──────────────────────────────────────────
@app.route('/api/pro/status', methods=['GET'])
def api_pro_status():
    """获取 Pro 版本状态（无需许可证验证）"""
    try:
        from modules.pro import is_pro, get_edition
        from modules.pro import get_instance_manager
        from modules.config.version import __version__ as pro_version_str

        im = get_instance_manager()
        stats = im.get_statistics()
        pro_flag = is_pro()
        edition_name = get_edition()

        return jsonify({
            'ok': True,
            'is_pro': pro_flag,
            'edition': edition_name,
            'version': pro_version_str,
            'release_date': '',
            'license': {
                'valid': pro_flag,
                'type': edition_name,
                'expires': '',
                'max_instances': -1 if pro_flag else 0,
                'features': ['all'] if pro_flag else [],
            },
            'instances': stats,
        })
    except ImportError:
        return jsonify({
            'ok': True,
            'is_pro': False,
            'edition': 'community',
            'version': '2.3.8',
            'license': {'valid': False, 'type': 'community', 'features': []},
            'instances': {'total_instances': 0},
        })
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/groups', methods=['GET'])
def api_pro_groups():
    """获取所有分组"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        groups = im.get_all_groups()
        # 兼容对象和字典两种格式
        result = []
        for g in groups:
            if isinstance(g, dict):
                result.append(g)
            else:
                result.append(g.to_dict())
        return jsonify({
            'ok': True,
            'groups': result,
        })
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/groups', methods=['POST'])
def api_pro_add_group():
    """添加分组"""
    try:
        from modules.pro import get_instance_manager, InstanceGroup
        data = request.get_json()
        group = InstanceGroup(
            name=data.get('name', ''),
            description=data.get('description', ''),
            color=data.get('color', '#378ADD'),
        )
        im = get_instance_manager()
        result = im.add_group(group)
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/groups/<path:group_name>', methods=['DELETE'])
def api_pro_delete_group(group_name):
    """删除分组"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        result = im.delete_group(group_name)
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/statistics', methods=['GET'])
def api_pro_statistics():
    """获取全局统计（按当前身份重算，避免通过聚合数字反推他人资产）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        im = get_instance_manager()
        stats = im.get_statistics()
        user = principal_from_session()
        if user is not None and not user.is_anonymous and not user.is_admin:
            visible = filter_visible(
                user, im.get_all_instances(mask_password=True), 'instance')
            by_type, by_group = {}, {}
            for inst in visible:
                by_type[inst.get('db_type', '')] = by_type.get(inst.get('db_type', ''), 0) + 1
                grp = inst.get('group') or 'development'
                by_group[grp] = by_group.get(grp, 0) + 1
            stats['total_instances'] = len(visible)
            stats['enabled_instances'] = len([i for i in visible if i.get('enabled')])
            stats['by_type'] = by_type
            stats['by_group'] = by_group
        stats['global_health_score'] = im.get_global_health_score()
        return jsonify({'ok': True, 'statistics': stats})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/health-score', methods=['GET'])
def api_pro_health_score():
    """获取全局健康评分"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        score = im.get_global_health_score()
        return jsonify({
            'ok': True,
            'score': score,
            'level': 'critical' if score <= 30 else 'high' if score <= 50 else 'medium' if score <= 70 else 'low' if score <= 85 else 'healthy',
        })
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/dashboard', methods=['GET'])
def api_pro_dashboard():
    """获取首页健康评分仪表盘数据"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()

        # 获取全局评分
        score = im.get_global_health_score()
        level = 'critical' if score <= 30 else 'high' if score <= 50 else 'medium' if score <= 70 else 'low' if score <= 85 else 'healthy'

        # 获取风险统计（从最近巡检记录）
        conn = sqlite3.connect(im.db_file)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # 获取所有实例最新巡检的风险分布
        cursor.execute("""
            SELECT h.risk_level, COUNT(*) as cnt
            FROM (
                SELECT instance_id, MAX(inspect_time) as latest
                FROM inspection_history GROUP BY instance_id
            ) latest
            JOIN inspection_history h
              ON h.instance_id = latest.instance_id
             AND h.inspect_time = latest.latest
            GROUP BY h.risk_level
        """)
        risk_rows = cursor.fetchall()
        risk_breakdown = {'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'healthy': 0}
        for row in risk_rows:
            risk_breakdown[row['risk_level'] or 'healthy'] = row['cnt']

        # 获取最新巡检记录
        cursor.execute("""
            SELECT h.instance_id, h.instance_name, h.db_type, h.inspect_time,
                   h.health_score, h.risk_count, h.risk_level
            FROM (
                SELECT instance_id, MAX(inspect_time) as latest
                FROM inspection_history GROUP BY instance_id
            ) latest
            JOIN inspection_history h
              ON h.instance_id = latest.instance_id
             AND h.inspect_time = latest.latest
            LIMIT 10
        """)
        latest_rows = cursor.fetchall()

        # 聚合健康分趋势（按日平均，近 30 天）——来自 instance_trend 真实数据
        cursor.execute("""
            SELECT date, AVG(health_score) as avg_score
            FROM instance_trend
            GROUP BY date ORDER BY date DESC LIMIT 30
        """)
        trend_rows = cursor.fetchall()

        # 实例矩阵（各实例最新巡检真实数据）
        instances = [{
            'instance_id': r['instance_id'],
            'instance_name': r['instance_name'],
            'db_type': r['db_type'],
            'health_score': r['health_score'],
            'risk_level': r['risk_level'],
            'inspect_time': r['inspect_time'],
        } for r in latest_rows]

        conn.close()

        trend = [{'date': r['date'], 'score': round(r['avg_score'])} for r in reversed(trend_rows)]

        # 总实例数和已巡检实例数
        stats = im.get_statistics()
        total_instances = stats.get('total_instances', 0)
        inspected_count = len(latest_rows)

        return jsonify({
            'ok': True,
            'total_score': score,
            'level': level,
            'risk_breakdown': risk_breakdown,
            'trend': trend,
            'instances': instances,
            'total_instances': total_instances,
            'inspected_count': inspected_count,
            'has_history': inspected_count > 0,
        })

    except ImportError:
        return jsonify({'ok': False, 'error': 'Pro 模块未安装'})
    except Exception as e:
        import traceback; traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/history', methods=['GET'])
def api_pro_inspection_history():
    """获取巡检历史（派生数据跟随数据源归属）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible, assert_visible
        instance_id = request.args.get('instance_id')
        limit = int(request.args.get('limit', 100))
        im = get_instance_manager()
        user = principal_from_session()
        if instance_id:
            ok, err = assert_visible(user, 'instance', instance_id)
            if not ok:
                return jsonify({'ok': False, **err}), 403
        else:
            # 未指定数据源时，只保留当前身份可见数据源的历史
            visible_ids = {
                i.get('id') for i in filter_visible(
                    user, im.get_all_instances(mask_password=True), 'instance')
            }
            history = [
                h for h in im.get_inspection_history(None, limit)
                if h.get('instance_id') in visible_ids
            ]
            return jsonify({'ok': True, 'history': history})
        history = im.get_inspection_history(instance_id, limit)
        return jsonify({'ok': True, 'history': history})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/trend/<instance_id>', methods=['GET'])
def api_pro_instance_trend(instance_id):
    """获取实例健康趋势"""
    try:
        from modules.pro import get_instance_manager
        days = int(request.args.get('days', 30))
        im = get_instance_manager()
        trend = im.get_instance_trend(instance_id, days)
        return jsonify({'ok': True, 'trend': trend})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/instances/import', methods=['POST'])
def api_pro_import_instances():
    """从 CSV 批量导入实例"""
    try:
        from modules.pro import get_instance_manager
        data = request.get_json()
        csv_content = data.get('csv_content', '')

        if not csv_content:
            return jsonify({'ok': False, 'error': '请提供 CSV 内容'})

        im = get_instance_manager()
        before = {i.get('id') for i in im.get_all_instances()}
        result = im.batch_add_from_csv(csv_content)
        try:
            from modules.access import principal_from_session, set_owner
            user = principal_from_session()
            for iid in {i.get('id') for i in im.get_all_instances()} - before:
                set_owner('instance', iid, user)
        except Exception as _own_err:
            print('[access] 导入数据源归属登记失败: ' + str(_own_err))
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/instances/export-json', methods=['GET'])
def api_pro_export_instances_json():
    """导出数据源为 JSON（升级/换机迁移）。

    with_password=1 时导出明文密码——仅管理员可用；普通用户导出的文件
    不含密码字段，导入后需重新录入。可见性过滤与 CSV 导出一致。
    """
    try:
        import json
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        im = get_instance_manager()
        user = principal_from_session()
        visible = filter_visible(
            user, im.get_all_instances(mask_password=True), 'instance')
        ids = [i.get('id') for i in visible]
        with_pwd = request.args.get('with_password') in ('1', 'true')
        if with_pwd and not session.get('is_admin', False):
            return jsonify({'ok': False, 'error': '含密码导出仅管理员可用'}), 403
        payload = im.export_json(include_password=with_pwd, ids=ids)
        fname = 'dbcheck-datasources-%s.json' % datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        resp = Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            mimetype='application/json')
        resp.headers['Content-Disposition'] = 'attachment; filename="%s"' % fname
        return resp
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/instances/import-json', methods=['POST'])
def api_pro_import_instances_json():
    """导入数据源 JSON（merge：同 id 覆盖更新，新数据源新增，密码重新加密）。"""
    try:
        import json
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, set_owner
        data = request.get_json(silent=True) or {}
        payload = data.get('payload')
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                return jsonify({'ok': False, 'error': 'JSON 解析失败，请确认选择的是导出文件'})
        if not isinstance(payload, dict):
            return jsonify({'ok': False, 'error': '请提供导出文件内容'})
        im = get_instance_manager()
        before = {i.get('id') for i in im.get_all_instances()}
        result = im.import_json(payload)
        try:
            user = principal_from_session()
            for iid in {i.get('id') for i in im.get_all_instances()} - before:
                set_owner('instance', iid, user)
        except Exception as _own_err:
            print('[access] JSON 导入数据源归属登记失败: ' + str(_own_err))
        return jsonify(result)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
#  Pro 数据源管理 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/pro/datasources', methods=['GET'])
def api_pro_datasources():
    """获取数据源列表（按当前身份过滤：租户硬隔离 + scope 软隔离）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        im = get_instance_manager()
        user = principal_from_session()
        instances = filter_visible(
            user, im.get_all_instances(mask_password=True), 'instance')
        # 叠加维护模式状态（maintaining / paused / ''=正常），供数据源列表
        # 「维护中」徽标与按监控状态筛选。collect_paused 字段本身已随实例
        # 字典返回（监控已停用），此处只补维护窗口维度。
        try:
            from modules.monitor.maintenance import get_maintenance_store
            smap = get_maintenance_store().status_map()
            for d in instances:
                d['maintenance_status'] = smap.get(str(d.get('id')), '')
        except Exception:
            for d in instances:
                d.setdefault('maintenance_status', '')
        return jsonify({'ok': True, 'datasources': instances})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>', methods=['GET'])
def api_pro_datasource(instance_id):
    """获取单个数据源（无权访问时返回 403 RESOURCE_NOT_VISIBLE）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        inst = im.get_instance(instance_id, mask_password=False)
        if not inst:
            return jsonify({'ok': False, 'error': '数据源不存在'})
        return jsonify({'ok': True, 'datasource': inst})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/decrypt', methods=['GET'])
def api_pro_datasource_decrypt(instance_id):
    """获取单个数据源（解密密码，供表单回填）

    明文密码是最高敏感数据，必须先过 PDP 可见性判定再解密。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.pro.instance_manager import _looks_like_encrypted_pwd
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        inst = im.get_instance_decrypted(instance_id)
        if not inst:
            return jsonify({'ok': False, 'error': '数据源不存在'})
        # 检查密码是否成功解密：对比"解密前的原始值"与"解密后的值"。
        # 只有当原始值确实是密文形态、且解密结果非空且不再是密文时，
        # 才算解密成功。.db_key 变更导致解密失败时 _decrypt_pwd 返回 ''，
        # 此处会判定为 false，前端据此清空密码框并提示重新输入，
        # 避免把密文当明文回填并送去数据库认证。
        raw = im.get_instance(instance_id, mask_password=False) or {}
        raw_pwd = raw.get('password') or ''
        pwd = inst.get('password') or ''
        if _looks_like_encrypted_pwd(raw_pwd):
            password_decrypted = bool(pwd) and not _looks_like_encrypted_pwd(pwd)
        else:
            # 原始值本就不是密文（明文旧数据 / 未设置密码），无需解密
            password_decrypted = True
        if not password_decrypted:
            # 解密失败：绝不把密文回传给前端
            inst['password'] = ''
        return jsonify({
            'ok': True,
            'datasource': inst,
            'password_decrypted': password_decrypted,
        })
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources', methods=['POST'])
def api_pro_datasource_add():
    """新增数据源"""
    try:
        from modules.pro import get_instance_manager
        from modules.pro.instance_manager import DatabaseInstance
        import uuid

        data = request.get_json()
        _db_type = data.get('db_type', 'mysql')
        inst = DatabaseInstance(
            id=str(uuid.uuid4())[:12],
            name=data.get('name', ''),
            db_type=_db_type,
            host=data.get('host', ''),
            port=int(data.get('port', 3306)),
            user=data.get('user', ''),
            password=data.get('password', ''),
            service_name=data.get('service_name', ''),
            database=data.get('database', ''),
            sysdba=bool(data.get('sysdba', False)),
            jdbc_url=data.get('jdbc_url', ''),
            ssh_host=data.get('ssh_host', ''),
            ssh_port=int(data.get('ssh_port', 22)),
            ssh_user=data.get('ssh_user', ''),
            ssh_password=data.get('ssh_password', ''),
            ssh_key_file=data.get('ssh_key_file', ''),
            ssh_enabled=bool(data.get('ssh_enabled', False)),
            ssh_tunnel=bool(data.get('ssh_tunnel', False)),
            # 宿主采集 OS 分流（auto/linux/windows）与 Windows 服务名单。
            # 与数据库连接方式无关，仅决定 SSH 服务器信息采集走哪份远端脚本。
            host_os=(data.get('host_os') or 'auto'),
            monitor_services=data.get('monitor_services', '') or '',
            gbase_server_name=data.get('gbase_server_name', ''),
            tenant=data.get('tenant', ''),
            seed_nodes=data.get('seed_nodes', ''),
            # SQL Server (JDBC) 类型缺省走 jdbc；其它类型保持 odbc（向后兼容）
            connection_mode=data.get('connection_mode') or ('jdbc' if _db_type == 'sqlserver_jdbc' else 'odbc'),
            encrypt=bool(data.get('encrypt', False)) if _db_type == 'sqlserver_jdbc' else False,
            trust_server_certificate=bool(data.get('trust_server_certificate', True)) if _db_type == 'sqlserver_jdbc' else True,
            driver_version=data.get('driver_version', '') or '',
            use_sid=bool(data.get('use_sid', False)),
            tags=data.get('tags', []),
            group=data.get('group') or 'development',
            description=data.get('description', ''),
        )
        im = get_instance_manager()
        result = im.add_instance(inst)
        # 登记归属：新建数据源默认 private（含密码/地址/SSH，最高敏感）
        if result.get('ok'):
            try:
                from modules.access import principal_from_session, set_owner
                set_owner('instance', result.get('instance_id') or inst.id,
                          principal_from_session())
            except Exception as _own_err:
                print('[access] 数据源归属登记失败: ' + str(_own_err))
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>', methods=['PUT'])
def api_pro_datasource_update(instance_id):
    """更新数据源（写操作：必须是拥有者或租户管理员）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        data = request.get_json()
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        result = im.update_instance(instance_id, data)
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/db_types', methods=['GET'])
def api_db_types():
    """返回所有可用的数据库类型（内置 + 插件）。

    统一从 dbtype_registry.load_all_db_types() 读元数据，不再硬编码内置字典。
    新增插件类型只要启用即在下拉中出现，无需改此函数。
    """
    result = []
    # 原生驱动类型白名单（走非 JDBC 驱动）：其余一律视为 JDBC 驱动。
    # 由业务事实决定，不在 dbtype_registry 另加字段。新增 JDBC 类数据库无需改这里。
    _NATIVE_DB_TYPES = {
        'tdsqlc_mysql', 'oracle', 'sqlserver',
        'redis', 'redis-cluster', 'mongodb',
    }
    for meta in load_all_db_types():
        result.append({
            'value': meta.db_type,
            'label': meta.label,
            'is_jdbc': meta.db_type not in _NATIVE_DB_TYPES,
            'description': meta.description,
            'icon': meta.icon,
            'emoji': meta.emoji,
            'is_plugin': meta.is_plugin,
            'port': meta.port,
            'user': meta.user,
            'compat_tag': meta.compat_tag,
            'default_database': meta.default_database,
            'show_database_field': meta.show_database_field,
            'sql_editor': meta.sql_editor,
            'protocol': meta.protocol,
        })
    return jsonify(result)



@app.route('/api/pro/datasources/<instance_id>', methods=['DELETE'])
def api_pro_datasource_delete(instance_id):
    """删除数据源，同时清理 history.db 趋势数据"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible, remove_owner
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        # 先获取实例信息（删除前）
        inst = im.get_instance(instance_id, mask_password=False)
        # 执行删除（instance_manager 内部已清 inspection_history + instance_trend）
        result = im.delete_instance(instance_id)
        # 同步清理归属登记表，避免主键垃圾堆积
        if result.get('ok'):
            try:
                remove_owner('instance', instance_id)
            except Exception:
                pass
        # 同步清理 history.db（旧趋势系统）
        if result.get('ok') and inst:
            try:
                from modules.inspection.analyzer import HistoryManager
                script_dir = BASE_DIR
                hm = HistoryManager(script_dir)
                db_type = inst.get('db_type', '')
                host = inst.get('host', '')
                port = int(inst.get('port', 3306))
                for i in hm.list_instances():
                    if (i.get('db_type') == db_type and
                            i.get('host') == host and
                            int(i.get('port', 0)) == port):
                        hm.delete_instance(i.get('key', ''))
            except Exception as e:
                print('清理 history.db 失败: ' + str(e))
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/state', methods=['POST'])
def api_pro_datasource_state(instance_id):
    """启用/停用数据源（生命周期管理后端入口，非纯前端状态切换）。

    请求体: {"action": "disable"|"enable", "reason": "停用原因(停用时必填)"}
    - disable: 停用。保留全部配置，停止实时监控采集/自动巡检/自动告警，
      记录停用原因并写入审计表（操作人/时间/类型/原因）。
    - enable:  启用。无需重填配置，恢复原有监控巡检告警配置，从启用时刻起
      恢复 SLA 统计；停用时段不补计为宕机。
    权限：与编辑/删除一致（拥有者或租户管理员，assert_visible）。

    操作人一律取会话身份（P1-4 修正）：不接受请求体覆盖，避免客户端伪造
    审计操作人。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        data = request.get_json() or {}
        action = str(data.get('action', '')).lower()
        if action not in ('enable', 'disable'):
            return jsonify({'ok': False, 'error': 'action 必须为 enable 或 disable'}), 400
        # 停用必须填写原因（审计可追溯）；启用原因可选
        reason = str(data.get('reason', '') or '').strip()
        if action == 'disable' and not reason:
            return jsonify({'ok': False, 'error': '停用时必须填写停用原因'}), 400
        # 操作人：强制取会话身份（无会话/取不到时退回 system），不接受请求体覆盖
        operator = 'system'
        if user is not None:
            try:
                operator = getattr(user, 'display_name', '') or getattr(user, 'username', '') or 'system'
            except Exception:
                operator = 'system'
        result = im.set_instance_state(instance_id, action == 'enable',
                                       reason=reason, operator=operator)
        # P1-2：启用成功后主动触发一轮连接检测（非阻塞），让实例状态立即
        # 刷新为真实连接结果，而不是等下一个采集周期才发现已启用。停用无需
        # 触发（实例按 enabled 过滤，采集器自然跳过）。
        if result.get('ok') and action == 'enable':
            try:
                from modules.monitor.unified_collector import get_unified_collector
                c = get_unified_collector()
                if c.is_running:
                    c.trigger_collect()
            except Exception:
                pass  # 触发失败不影响启停结果（状态由下一轮采集兜底刷新）
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/lifecycle', methods=['GET'])
def api_pro_datasource_lifecycle(instance_id):
    """查询单个数据源的生命周期（启停）审计历史。"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        history = im.get_lifecycle_history(instance_id)
        return jsonify({'ok': True, 'instance_id': instance_id, 'history': history})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/test', methods=['POST'])
def api_pro_datasource_test(instance_id):
    """测试数据源连接（会用到真实明文密码，必须先过可见性判定）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        result = im.test_connection(instance_id)
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ═══════════════════════════════════════════════════════════
# 数据源维护模式（计划内维护：监控启停 / 告警静默 / SLA 排除）
# 窗口与记录持久化在 data/maintenance.db（modules/monitor/maintenance.py），
# 采集器每轮调用 expire_due() 做到期激活/自动结束；本组 API 只负责
# 创建、查询、手动结束与监控启停开关，不重复实现状态判定。
# ═══════════════════════════════════════════════════════════

def _maintenance_parse_ts(v):
    """解析前端时间参数：epoch 秒（数值/数字字符串）或 ISO 字符串；无效返回 None。"""
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    try:
        return float(s)
    except ValueError:
        pass
    try:
        from datetime import datetime as _dt
        return _dt.fromisoformat(s).timestamp()
    except Exception:
        return None


def _maintenance_operator(user):
    """审计操作人：登录用户名优先，退回显示名。"""
    if user is None:
        return ''
    return getattr(user, 'username', '') or getattr(user, 'display_name', '') or ''


def _maintenance_trigger_recheck():
    """维护状态变化后立即触发一轮采集（复用既有 trigger 机制）。

    用途：创建「暂停采集」维护 / 结束维护 / 恢复监控时，让采集循环马上
    重检该实例状态（移出旧帧或恢复采集、告警按维护前状态重判），不必等
    下一个 15s 周期。采集器未启动时静默跳过，不影响 API 返回。
    """
    try:
        from modules.monitor.unified_collector import get_unified_collector
        c = get_unified_collector()
        if c.is_running:
            c.trigger_collect()
    except Exception:
        pass


@app.route('/api/pro/datasources/<instance_id>/maintenance', methods=['GET'])
def api_pro_datasource_maintenance(instance_id):
    """获取数据源维护模式状态：当前状态 + 生效中窗口 + 最近维护记录。

    status 口径（前端徽标/筛选共用）：
    - 'monitor_paused'      监控已停用（数据源级 collect_paused）
    - 'maintenance_paused'  维护中且暂停采集（窗口 continue_collect=0）
    - 'maintaining'         维护中（含预约待生效，继续采集）
    - 'normal'              正常监控
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        from modules.monitor.maintenance import get_maintenance_store
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        inst = im.get_instance(instance_id, mask_password=True)
        if not inst:
            return jsonify({'ok': False, 'error': '数据源不存在'}), 404
        mstore = get_maintenance_store()
        windows = mstore.list_windows(iid=instance_id, include_ended=False)
        records = mstore.list_records(iid=instance_id, limit=50)
        active = [w for w in windows if w.get('status') == 'active']
        if inst.get('collect_paused'):
            status = 'monitor_paused'
        elif any(not w.get('continue_collect') for w in active):
            status = 'maintenance_paused'
        elif windows:
            status = 'maintaining'
        else:
            status = 'normal'
        return jsonify({'ok': True, 'status': status,
                        'collect_paused': bool(inst.get('collect_paused')),
                        'windows': windows, 'records': records})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/maintenance', methods=['POST'])
def api_pro_datasource_maintenance_create(instance_id):
    """创建维护窗口：立即维护（immediate）/ 预约维护（scheduled）。

    body:
      mode               'immediate'（默认）| 'scheduled'
      start_ts / end_ts  epoch 秒或 ISO 字符串；scheduled 必填 start_ts
      duration_minutes   预设/自定义时长（分钟）：immediate 时 end=now+时长；
                         scheduled 时 end=start+时长（end_ts 优先）
      reason             维护原因（≤500 字）
      continue_collect   维护期间是否继续采集（默认 true）
      pause_alert        维护期间是否暂停告警（默认 true）
      sla_exclude        维护时段是否排除在 SLA 统计外（默认 true）
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        from modules.monitor.maintenance import get_maintenance_store
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        inst = im.get_instance(instance_id, mask_password=True)
        if not inst:
            return jsonify({'ok': False, 'error': '数据源不存在'}), 404
        data = request.get_json() or {}
        mode = data.get('mode') or 'immediate'
        if mode not in ('immediate', 'scheduled'):
            return jsonify({'ok': False, 'error': "mode 仅支持 immediate / scheduled"}), 400
        now = time.time()
        start_ts = _maintenance_parse_ts(data.get('start_ts'))
        end_ts = _maintenance_parse_ts(data.get('end_ts'))
        try:
            dur = float(data.get('duration_minutes')) if data.get('duration_minutes') not in (None, '') else None
        except (TypeError, ValueError):
            dur = None
        if dur is not None and dur <= 0:
            return jsonify({'ok': False, 'error': '维护时长必须大于 0'}), 400
        if mode == 'scheduled':
            if start_ts is None:
                return jsonify({'ok': False, 'error': '预约维护必须提供开始时间'}), 400
            if start_ts <= now:
                return jsonify({'ok': False, 'error': '预约开始时间必须晚于当前时间'}), 400
        else:
            if end_ts is None and dur:
                end_ts = now + dur * 60.0
        if end_ts is not None:
            ref = start_ts if start_ts else now
            if end_ts <= ref:
                return jsonify({'ok': False, 'error': '结束时间必须晚于开始时间'}), 400
        reason = str(data.get('reason') or '')[:500]
        mstore = get_maintenance_store()
        w = mstore.create_window(
            instance_id, mode=mode, start_ts=start_ts, end_ts=end_ts,
            reason=reason, operator=_maintenance_operator(user),
            continue_collect=bool(data.get('continue_collect', True)),
            pause_alert=bool(data.get('pause_alert', True)),
            sla_exclude=bool(data.get('sla_exclude', True)),
            name=inst.get('name') or '', db_type=inst.get('db_type') or '')
        # 立即重检：暂停采集型维护需要马上把旧帧移出快照并落 MONITOR 心跳；
        # 继续采集型维护重检无副作用（下一轮照常采集）。
        _maintenance_trigger_recheck()
        return jsonify({'ok': True, 'window': w})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/maintenance/end', methods=['POST'])
def api_pro_datasource_maintenance_end(instance_id):
    """手动结束（或取消未开始的）维护窗口，并立即重检数据库状态。

    body: {window_id}
    结束后监控/告警恢复维护前配置：实例恢复采集（或维持采集），告警状态机
    按维护前状态重判——仍故障则照常恢复告警，已恢复则不发重复通知。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        from modules.monitor.maintenance import get_maintenance_store
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        data = request.get_json() or {}
        wid = str(data.get('window_id') or '')
        if not wid:
            return jsonify({'ok': False, 'error': '缺少 window_id'}), 400
        mstore = get_maintenance_store()
        w = mstore.get_window(wid)
        if not w:
            return jsonify({'ok': False, 'error': '维护窗口不存在'}), 404
        if str(w.get('iid')) != str(instance_id):
            return jsonify({'ok': False, 'error': '维护窗口不属于该数据源'}), 400
        result = mstore.end_window(wid, end_reason='manual',
                                   operator=_maintenance_operator(user))
        # 立即重检：恢复该实例的采集与告警评估（复用既有 trigger 机制）。
        _maintenance_trigger_recheck()
        return jsonify({'ok': True, 'window': result})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/<instance_id>/maintenance/monitor', methods=['POST'])
def api_pro_datasource_maintenance_monitor(instance_id):
    """独立启停数据库监控（数据源级 collect_paused 开关，与维护窗口解耦）。

    body: {paused: true|false}
    - paused=true  → 监控已停用：暂停采集、不参与大屏健康/性能汇总，
      SLA 记 MONITOR（监控中断不计宕机）；告警状态冻结保留。
    - paused=false → 恢复监控：立即触发一轮重检，告警按停用前状态重判。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, assert_visible
        im = get_instance_manager()
        user = principal_from_session()
        ok, err = assert_visible(user, 'instance', instance_id)
        if not ok:
            return jsonify({'ok': False, **err}), 403
        inst = im.get_instance(instance_id, mask_password=True)
        if not inst:
            return jsonify({'ok': False, 'error': '数据源不存在'}), 404
        data = request.get_json() or {}
        paused = bool(data.get('paused'))
        result = im.update_instance(instance_id, {'collect_paused': paused})
        if result.get('ok'):
            # 恢复监控时立即重检；停用时采集循环下一轮自然移出，无需触发。
            if not paused:
                _maintenance_trigger_recheck()
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/maintenance/status', methods=['GET'])
def api_pro_maintenance_status():
    """全局维护状态（监控大屏统计/筛选、数据源列表徽标共用，按可见性过滤）。

    返回：
      status_map     {iid: 'maintaining'|'paused'} 生效中的维护窗口
      collect_paused [iid] 监控已停用的数据源
      windows        生效中（pending/active）的窗口明细
    """
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        from modules.monitor.maintenance import get_maintenance_store
        im = get_instance_manager()
        user = principal_from_session()
        instances = filter_visible(
            user, im.get_all_instances(mask_password=True), 'instance')
        visible = {str(d.get('id')) for d in instances}
        mstore = get_maintenance_store()
        smap = {k: v for k, v in mstore.status_map().items() if k in visible}
        windows = [w for w in mstore.active_windows()
                   if str(w.get('iid')) in visible]
        paused_ids = sorted({str(d.get('id')) for d in instances
                             if d.get('collect_paused')} & visible)
        return jsonify({'ok': True, 'status_map': smap,
                        'collect_paused': paused_ids, 'windows': windows})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/test-connection', methods=['POST'])
def api_pro_datasources_test_conn():
    """测试数据库连接（直接传参）

    统一连接测试分发：注册表 -> 插件 connect_test 复用 -> 兜底。
    新增复用 MySQL/PG/Oracle 等协议的插件只需在 plugin.json 写 connect_test
    字段即可接入，无需在此追加 elif 分支。
    """
    try:
        data = request.get_json() or {}
        db_type = data.get('db_type', 'mysql')
        host = data.get('host', '')

        if not host:
            return jsonify({'ok': False, 'error': '请输入主机地址'})

        result = _conn_test_with_timeout(db_type, data, 'pro')
        return jsonify(result)
    except ImportError as e:
        return jsonify({'ok': False, 'error': f'驱动未安装: {e}'})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/pro/datasources/export', methods=['GET'])
def api_pro_datasources_export():
    """导出数据源 CSV（仅导出当前身份可见的数据源）"""
    try:
        from modules.pro import get_instance_manager
        from modules.access import principal_from_session, filter_visible
        im = get_instance_manager()
        user = principal_from_session()
        visible = filter_visible(
            user, im.get_all_instances(mask_password=True), 'instance')
        # export_csv() 是全量导出，这里按可见集合重新生成，避免越权带走他人资产
        import csv
        import io
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=[
            'name', 'db_type', 'host', 'port', 'user', 'password',
            'service_name', 'sysdba', 'group', 'tags', 'description'
        ])
        writer.writeheader()
        for inst in visible:
            writer.writerow({
                'name': inst.get('name', ''),
                'db_type': inst.get('db_type', ''),
                'host': inst.get('host', ''),
                'port': inst.get('port', ''),
                'user': inst.get('user', ''),
                'password': '',  # 永不导出密码
                'service_name': inst.get('service_name', ''),
                'sysdba': inst.get('sysdba', 0),
                'group': inst.get('group') or 'development',
                'tags': ','.join(inst.get('tags') or []),
                'description': inst.get('description', ''),
            })
        return jsonify({'ok': True, 'csv': output.getvalue()})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/datasources/import', methods=['POST'])
def api_pro_datasources_import():
    """导入数据源 CSV（新建的数据源登记到当前身份名下）"""
    try:
        from modules.pro import get_instance_manager
        data = request.get_json()
        csv_content = data.get('csv_content', '')
        im = get_instance_manager()
        before = {i.get('id') for i in im.get_all_instances()}
        result = im.batch_add_from_csv(csv_content)
        try:
            from modules.access import principal_from_session, set_owner
            user = principal_from_session()
            for iid in {i.get('id') for i in im.get_all_instances()} - before:
                set_owner('instance', iid, user)
        except Exception as _own_err:
            print('[access] 导入数据源归属登记失败: ' + str(_own_err))
        return jsonify(result)
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
#  Oracle 连接辅助函数（厚模式回退）
# ══════════════════════════════════════════════════════════════

def _connect_oracle_thick_fallback(user, password, dsn, sysdba=False):
    """
    Oracle 连接，自动处理 thin → thick mode 回退（用于 11g 及以下）
    返回 conn 对象，失败则抛异常
    """
    import oracledb
    params = {"user": user, "password": password, "dsn": dsn}
    if sysdba:
        params["mode"] = oracledb.SYSDBA

    try:
        return oracledb.connect(**params)
    except Exception as e:
        err_msg = str(e)
        if 'DPY-3010' not in err_msg and 'DPY-3015' not in err_msg:
            raise
        # thin mode 不支持 11g / 老密码验证器(0x939)，尝试 thick mode
        _thick_ok = False
        try:
            oracledb.init_oracle_client()
            _thick_ok = True
        except Exception:
            pass
        # 使用辅助函数查找 Oracle Client 目录（支持 lib/ 子目录）
        if not _thick_ok:
            _lib_dir = _find_oracle_client_lib_dir()
            if _lib_dir:
                try:
                    oracledb.init_oracle_client(lib_dir=_lib_dir)
                    _thick_ok = True
                except Exception:
                    pass
        # 尝试用户配置的路径
        if not _thick_ok:
            try:
                import json
                with open(paths.DBC_CONFIG_PATH) as f:
                    _cfg = json.load(f)
                _lib_dir = _cfg.get('oracle_client_lib_dir', '')
                if _lib_dir and os.path.isdir(_lib_dir):
                    oracledb.init_oracle_client(lib_dir=_lib_dir)
                    _thick_ok = True
            except Exception:
                pass
        if not _thick_ok:
            raise RuntimeError(
                'Oracle 11g 及以下版本超出 oracledb thin 模式支持范围（12.1+），'
                'thick 回退需要 Oracle Instant Client 但未检测到。'
                '推荐改用数据源类型「Oracle (JDBC)」连接 11g——在「数据库驱动管理」页上传 '
                'ojdbc6/ojdbc8 驱动 jar 即可，无需 Instant Client。')
        return oracledb.connect(**params)


def _connect_oracle_jdbc_for_editor(db_info):
    """[禁止在主进程调用] Oracle JDBC 连接必须走隔离子进程。

    ⚠️ JPype 启动 JVM 会钉死 gevent hub，导致整个 Web UI 冻结。SQL 编辑器
    的四个 API 一律通过 ``run_jdbc_editor_subprocess('oracle_jdbc', ...)``
    在干净子进程里执行。保留此函数只为给出明确错误，避免误用再次冻结全站。
    """
    raise RuntimeError(
        '禁止在 Web 主进程启动 Oracle JDBC（会冻结整个界面）；'
        '请改用 run_jdbc_editor_subprocess() 隔离子进程。'
    )


# ══════════════════════════════════════════════════════════════
#  SQL 编辑器 API（数据库树 / 对象列表）
# ══════════════════════════════════════════════════════════════

@app.route('/api/pro/datasources/<ds_id>/databases', methods=['GET'])
def api_ds_databases(ds_id):
    """返回某数据源的数据库列表（会用真实密码连库，必须先过可见性判定）"""
    from modules.pro import get_instance_manager
    from modules.access import principal_from_session, assert_visible
    mgr = get_instance_manager()
    user = principal_from_session()
    ok, err = assert_visible(user, 'instance', ds_id)
    if not ok:
        return jsonify({'ok': False, **err}), 403
    inst = mgr.get_instance_decrypted(ds_id)
    if not inst:
        return jsonify({'error': f'数据源不存在: {ds_id}'}), 404

    raw_db_type = inst.get('db_type', '').lower()
    db_type = raw_db_type.replace('oracle_full', 'oracle').replace('_jdbc', '')
    if db_type == 'pg':
        db_type = 'postgresql'
    host     = inst.get('host', '')
    port     = int(inst.get('port', 3306))
    user     = inst.get('user', '')
    pwd      = inst.get('password') or ''
    timeout  = 10

    try:
        databases = []
        if db_type == 'oceanbase':
            import pymysql
            _ob_tenant = inst.get('tenant', '') or ''
            _ob_user = user + '@' + _ob_tenant if _ob_tenant else user
            # OceanBase MySQL 租户：用户名须带 @tenant 才能路由到正确租户；
            # 查询主用 INFORMATION_SCHEMA（与 MySQL/TiDB 一致），SHOW DATABASES
            # 在部分 OceanBase 环境会触发 2013，作为兜底。
            conn = pymysql.connect(host=host, port=port, user=_ob_user, password=pwd,
                                   connect_timeout=timeout, charset='utf8mb4')
            cur = conn.cursor()
            try:
                cur.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA ORDER BY SCHEMA_NAME")
                databases = [r[0] for r in cur.fetchall()]
            except Exception:
                cur.execute("SHOW DATABASES")
                databases = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type in ('mysql', 'tidb', 'mariadb'):
            import pymysql
            conn = pymysql.connect(host=host, port=port, user=user, password=pwd,
                                   connect_timeout=timeout, charset='utf8mb4')
            cur = conn.cursor()
            cur.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA ORDER BY SCHEMA_NAME")
            databases = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type in ('postgresql', 'ivorysql', 'halodb', 'kingbase', 'hgdb'):
            import psycopg2
            # kingbase 默认库名为 kingbase，HGDB 默认库名为 highgo，HaloDB 默认业务库为 halo，PG/IvorySQL 为 postgres
            _pg_default_db = 'kingbase' if db_type == 'kingbase' else ('highgo' if db_type == 'hgdb' else ('ivorysql' if db_type == 'ivorysql' else ('halo' if db_type == 'halodb' else 'postgres')))
            conn = psycopg2.connect(host=host, port=port, user=user, password=pwd,
                                    dbname=_pg_default_db, connect_timeout=timeout)
            cur = conn.cursor()
            cur.execute("SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname")
            databases = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type == 'gbase':
            # GBase 8s 使用 JDBC 连接（统一走 main_gbase.connect_gbase_jdbc 共享入口，与 Inspector 一致；避免内联 jaydebeapi 绕开驱管理）
            from modules.entrypoints.main_gbase import connect_gbase_jdbc
            _db = inst.get('database', 'gbase01') or 'gbase01'
            _server = inst.get('gbase_server_name', 'gbase01') or 'gbase01'
            _drv = inst.get('driver_version', '') or ''
            try:
                conn, _jdbc_basename = connect_gbase_jdbc(host, int(port), user, pwd,
                                                          database=_db, gbase_server_name=_server,
                                                          driver_version=_drv)
            except Exception as _e:
                raise Exception(f'GBase 8s JDBC 内联连接失败：{_e}')
            cur = conn.cursor()
            # GBase 8s 用 sysmaster:sysdatabases 跨库查询所有数据库
            cur.execute("SELECT name FROM sysmaster:sysdatabases ORDER BY name")
            databases = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type == 'sqlserver':
            try:
                conn_str = _build_sqlserver_conn_str(host, port, user, pwd, timeout=timeout)
                import pyodbc
                conn = pyodbc.connect(conn_str)
                cur = conn.cursor()
                cur.execute("SELECT name FROM sys.databases ORDER BY name")
                databases = [r[0] for r in cur.fetchall()]
                conn.close()
            except Exception as e:
                print(f"[WARN] SQL Server 获取数据库列表失败: {e}")
                databases = []
        elif db_type == 'oracle':
            if raw_db_type == 'oracle_jdbc':
                # 隔离子进程执行（主进程启 JVM 会冻结整个 gevent Web UI）
                _r = run_jdbc_editor_subprocess('oracle_jdbc', inst, 'databases')
                if not _r.get('ok'):
                    raise RuntimeError(_r.get('error') or 'JDBC 子进程执行失败')
                databases = _r.get('databases') or []
            else:
                import oracledb
                svc = inst.get('service_name','') or ''
                sid = inst.get('sid','') or ''
                if svc:
                    dsn = oracledb.makedsn(host=host, port=int(port), service_name=svc)
                elif sid:
                    dsn = oracledb.makedsn(host=host, port=int(port), sid=sid)
                else:
                    return jsonify({'error': 'Oracle 数据源未配置 service_name 或 sid'}), 400
                sysdba = inst.get('sysdba', False)
                conn = _connect_oracle_thick_fallback(user, pwd, dsn, sysdba=sysdba)
                cur = conn.cursor()
                cur.execute("SELECT username FROM all_users ORDER BY username")
                databases = [r[0] for r in cur.fetchall()]
                conn.close()
        elif db_type == 'dm':
            import dmPython as dm
            conn = dm.connect(user=user, password=pwd, server=host, port=port)
            cur = conn.cursor()
            cur.execute("SELECT username FROM all_users ORDER BY username")
            system_dbs = ('SYSDBA', 'SYSAUDITOR', 'SYS', 'SYSSESSION', 'INFORMATION_SCHEMA')
            databases = [r[0] for r in cur.fetchall() if r[0].upper() not in system_dbs]
            conn.close()
        elif db_type == 'yashandb':
            import yasdb
            conn = yasdb.connect(host=host, port=int(port), user=user, password=pwd)
            cur = conn.cursor()
            cur.execute("SELECT username FROM SYS.ALL_USERS ORDER BY username")
            databases = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type == 'db2':
            from plugins.available.db2_jdbc.main_plugin import get_connection
            # DB2 连接时需指定库；优先用底层 JDBC 的 getMetaData().getCatalogs()
            # 列出实例下的所有数据库（DB2 的 catalog 即 database）。
            db_name = inst.get('database') or 'testdb'
            conn = get_connection(host, int(port), user, pwd, database=db_name)
            try:
                meta = conn.jdbc_conn.getMetaData()
                rs = meta.getCatalogs()
                databases = []
                while rs.next():
                    _c = rs.getString(1)
                    if _c:  # DB2 getCatalogs() 的 catalog 列为 Java null，跳过
                        databases.append(str(_c))
                try:
                    rs.close()
                except Exception:
                    pass
                if not databases:
                    databases = [db_name]
            except Exception:
                # 兜底：DB2 需在连接时指定库，列出已配置库为可接受的最小实现
                databases = [db_name]
            finally:
                conn.close()
        elif db_type == 'mongodb':
            # MongoDB：复用插件 connection_config 构建 URI/client，按 importlib 懒加载规避同名污染
            import importlib.util, os
            _plugin_dir = os.path.join(str(PROJECT_ROOT), 'plugins', 'available', 'mongodb')
            _spec = importlib.util.spec_from_file_location(
                "mongodb_connection_config",
                os.path.join(_plugin_dir, "connection_config.py"),
            )
            _CC = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_CC)
            MongoConnectionConfig = _CC.MongoConnectionConfig
            cfg = MongoConnectionConfig.from_ssh_info(inst)
            cfg.host = host
            cfg.port = int(port) if port else 27017
            cfg.user = user or ""
            cfg.password = pwd or ""
            cfg.database = inst.get('database') or 'admin'
            uri = cfg.build_uri()
            kwargs = cfg.build_client_kwargs()
            from pymongo import MongoClient
            client = MongoClient(uri, **kwargs)
            try:
                databases = client.list_database_names()
                if not databases:
                    databases = [inst.get('database') or 'admin']
            except Exception:
                # 连接失败：不再静默伪装成 admin（否则用户以为可连，
                # 点进 objects 才暴露连接被拒），直接交由外层返回真实错误
                client.close()
                raise
            client.close()
        elif db_type == 'clickhouse':
            from plugins.available.clickhouse_jdbc.main_plugin import get_connection
            conn = get_connection(host, int(port), user, pwd, database='default')
            try:
                cur = conn.cursor()
                cur.execute("SHOW DATABASES")
                databases = [r[0] for r in cur.fetchall()]
                cur.close()
            finally:
                conn.close()
        elif db_type == 'redis':
            import redis
            _kw = dict(
                host=host,
                port=int(port) or 6379,
                password=pwd or None,
                socket_timeout=10,
                socket_connect_timeout=10,
                decode_responses=True,
                encoding_errors='replace',
                protocol=2,
            )
            if user:
                _kw['username'] = user
            r = redis.Redis(**_kw)
            try:
                r.ping()
                try:
                    _count = int((r.config_get('databases') or {}).get('databases', 16))
                except Exception:
                    _count = 16
                databases = []
                for i in range(_count):
                    try:
                        _c = redis.Redis(**_kw)
                        _c.select(i)
                        if _c.dbsize() > 0:
                            databases.append(str(i))
                        _c.close()
                    except Exception:
                        pass
                if not databases:
                    databases = [str(inst.get('database') or 0)]
            finally:
                r.close()
        else:
            return jsonify({'error': f'暂不支持该数据库类型: {db_type}'}), 400

        return jsonify({'databases': databases, 'db_type': db_type})
    except Exception as e:
        return jsonify({'error': str(e), 'db_type': db_type}), 500


@app.route('/api/pro/datasources/<ds_id>/objects', methods=['GET'])
def api_ds_objects(ds_id):
    """返回某数据库下的表、视图等对象"""
    database = request.args.get('database', '').strip()
    if not database:
        return jsonify({'error': '缺少 database 参数'}), 400

    from modules.pro import get_instance_manager
    from modules.access import principal_from_session, assert_visible
    mgr = get_instance_manager()
    user = principal_from_session()
    ok, err = assert_visible(user, 'instance', ds_id)
    if not ok:
        return jsonify({'ok': False, **err}), 403
    inst = mgr.get_instance_decrypted(ds_id)
    if not inst:
        return jsonify({'error': f'数据源不存在: {ds_id}'}), 404

    raw_db_type = inst.get('db_type', '').lower()
    db_type = raw_db_type.replace('oracle_full', 'oracle').replace('_jdbc', '')
    if db_type == 'pg':
        db_type = 'postgresql'
    host    = inst.get('host', '')
    port    = int(inst.get('port', 3306))
    user    = inst.get('user', '')
    pwd     = inst.get('password') or ''
    timeout = 10

    try:
        tables, views = [], []
        if db_type == 'oceanbase':
            import pymysql
            _ob_tenant = inst.get('tenant', '') or ''
            _ob_user = user + '@' + _ob_tenant if _ob_tenant else user
            _db_safe = database.replace('`', '``')   # 反引号转义，防注入
            conn = pymysql.connect(host=host, port=port, user=_ob_user, password=pwd,
                                   database=database, connect_timeout=timeout, charset='utf8mb4')
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
                    "WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME",
                    (database,)
                )
                for row in cur.fetchall():
                    if row[1] == 'BASE TABLE':
                        tables.append(row[0])
                    elif row[1] == 'VIEW':
                        views.append(row[0])
            except Exception:
                cur.execute(f"SHOW FULL TABLES FROM `{_db_safe}`")
                for row in cur.fetchall():
                    if row[1] == 'BASE TABLE':
                        tables.append(row[0])
                    elif row[1] == 'VIEW':
                        views.append(row[0])
            conn.close()
        elif db_type in ('mysql', 'tidb', 'mariadb'):
            import pymysql
            conn = pymysql.connect(host=host, port=port, user=user, password=pwd,
                                   database=database, connect_timeout=timeout, charset='utf8mb4')
            cur = conn.cursor()
            cur.execute(
                "SELECT TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME",
                (database,)
            )
            for row in cur.fetchall():
                if row[1] == 'BASE TABLE':
                    tables.append(row[0])
                elif row[1] == 'VIEW':
                    views.append(row[0])
            conn.close()
        elif db_type in ('postgresql', 'ivorysql', 'halodb', 'kingbase', 'hgdb'):
            import psycopg2
            conn = psycopg2.connect(host=host, port=port, user=user, password=pwd,
                                    dbname=database, connect_timeout=timeout)
            cur = conn.cursor()
            # 查所有非系统 schema 的表
            cur.execute(
                "SELECT schemaname, tablename FROM pg_catalog.pg_tables "
                "WHERE schemaname NOT IN ('pg_catalog','information_schema','pg_toast') "
                "ORDER BY schemaname, tablename"
            )
            tables = [r[0] + '.' + r[1] if r[0] != 'public' else r[1] for r in cur.fetchall()]
            cur.execute(
                "SELECT schemaname, viewname FROM pg_catalog.pg_views "
                "WHERE schemaname NOT IN ('pg_catalog','information_schema') "
                "ORDER BY schemaname, viewname"
            )
            views = [r[0] + '.' + r[1] if r[0] != 'public' else r[1] for r in cur.fetchall()]
            conn.close()
        elif db_type == 'gbase':
            # GBase 8s 使用 JDBC 连接（统一走 main_gbase.connect_gbase_jdbc 共享入口，与 Inspector 一致）
            from modules.entrypoints.main_gbase import connect_gbase_jdbc
            _db = database or 'gbase01'
            _server = inst.get('gbase_server_name', 'gbase01') or 'gbase01'
            _drv = inst.get('driver_version', '') or ''
            try:
                conn, _jdbc_basename = connect_gbase_jdbc(host, int(port), user, pwd,
                                                          database=_db, gbase_server_name=_server,
                                                          driver_version=_drv)
            except Exception as _e:
                raise Exception(f'GBase 8s JDBC 内联连接失败：{_e}')
            cur = conn.cursor()
            # GBase 8s 用 systables 系统表获取表/视图列表
            cur.execute(
                "SELECT tabname, tabtype FROM systables "
                "WHERE tabtype IN ('T','V') ORDER BY tabname"
            )
            for row in cur.fetchall():
                if row[1] == 'T':
                    tables.append(row[0])
                elif row[1] == 'V':
                    views.append(row[0])
            conn.close()
        elif db_type == 'sqlserver':
            conn_str = _build_sqlserver_conn_str(host, port, user, pwd, database=database, timeout=timeout)
            import pyodbc
            conn = pyodbc.connect(conn_str)
            cur = conn.cursor()
            cur.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_TYPE='BASE TABLE' AND TABLE_CATALOG=? ORDER BY TABLE_NAME",
                (database,)
            )
            tables = [r[0] for r in cur.fetchall()]
            cur.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_TYPE='VIEW' AND TABLE_CATALOG=? ORDER BY TABLE_NAME",
                (database,)
            )
            views = [r[0] for r in cur.fetchall()]
            conn.close()
        elif db_type == 'oracle':
            owner = (database or '').upper()
            if raw_db_type == 'oracle_jdbc':
                _r = run_jdbc_editor_subprocess('oracle_jdbc', inst, 'objects', database=database)
                if not _r.get('ok'):
                    raise RuntimeError(_r.get('error') or 'JDBC 子进程执行失败')
                tables = _r.get('tables') or []
                views = _r.get('views') or []
            else:
                import oracledb
                svc = inst.get('service_name','') or ''
                sid = inst.get('sid','') or ''
                if svc:
                    dsn = oracledb.makedsn(host=host, port=int(port), service_name=svc)
                elif sid:
                    dsn = oracledb.makedsn(host=host, port=int(port), sid=sid)
                else:
                    return jsonify({'error': 'Oracle 数据源未配置 service_name 或 sid'}), 400
                sysdba = inst.get('sysdba', False)
                if sysdba:
                    conn = oracledb.connect(user=user, password=pwd, dsn=dsn, mode=oracledb.AuthMode.SYSDBA)
                else:
                    conn = oracledb.connect(user=user, password=pwd, dsn=dsn)
                cur = conn.cursor()
                cur.execute(
                    "SELECT table_name FROM all_tables WHERE owner = :owner ORDER BY table_name",
                    {'owner': owner}
                )
                tables = [r[0] for r in cur.fetchall()]
                cur.execute(
                    "SELECT view_name FROM all_views WHERE owner = :owner ORDER BY view_name",
                    {'owner': owner}
                )
                views = [r[0] for r in cur.fetchall()]
                conn.close()
        elif db_type == 'dm':
            import dmPython as dm
            conn = dm.connect(user=user, password=pwd, server=host, port=port)
            cur = conn.cursor()
            owner = (database or '').upper()
            try:
                cur.execute(
                    'SELECT table_name FROM ALL_TABLES WHERE owner = ? ORDER BY table_name',
                    (owner,)
                )
                tables = [r[0] for r in cur.fetchall()]
            except Exception:
                pass
            try:
                cur.execute(
                    'SELECT view_name FROM ALL_VIEWS WHERE owner = ? ORDER BY view_name',
                    (owner,)
                )
                views = [r[0] for r in cur.fetchall()]
            except Exception:
                pass
            conn.close()
        elif db_type == 'yashandb':
            import yasdb
            conn = yasdb.connect(host=host, port=int(port), user=user, password=pwd)
            cur = conn.cursor()
            owner = (database or '').upper()
            try:
                cur.execute(
                    'SELECT table_name FROM SYS.ALL_TABLES WHERE owner = ? ORDER BY table_name',
                    (owner,)
                )
                tables = [r[0] for r in cur.fetchall()]
            except Exception:
                pass
            try:
                cur.execute(
                    'SELECT view_name FROM SYS.ALL_VIEWS WHERE owner = ? ORDER BY view_name',
                    (owner,)
                )
                views = [r[0] for r in cur.fetchall()]
            except Exception:
                pass
            conn.close()
        elif db_type == 'db2':
            from plugins.available.db2_jdbc.main_plugin import get_connection
            # DB2 系统目录 SYSCAT.TABLES 拆分表(T)/视图(V)，排除系统 schema
            conn = get_connection(host, int(port), user, pwd, database=database)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT TABNAME, TYPE FROM SYSCAT.TABLES "
                    "WHERE TABSCHEMA NOT LIKE 'SYS%' ORDER BY TABNAME"
                )
                for row in cur.fetchall():
                    if row[1] == 'T':
                        tables.append(row[0])
                    elif row[1] == 'V':
                        views.append(row[0])
                cur.close()
            except Exception:
                pass
            finally:
                conn.close()
        elif db_type == 'mongodb':
            # MongoDB：复用插件 connection_config 构建 URI/client，按 importlib 懒加载规避同名污染
            import importlib.util, os
            _plugin_dir = os.path.join(str(PROJECT_ROOT), 'plugins', 'available', 'mongodb')
            _spec = importlib.util.spec_from_file_location(
                "mongodb_connection_config",
                os.path.join(_plugin_dir, "connection_config.py"),
            )
            _CC = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_CC)
            MongoConnectionConfig = _CC.MongoConnectionConfig
            cfg = MongoConnectionConfig.from_ssh_info(inst)
            cfg.host = host
            cfg.port = int(port) if port else 27017
            cfg.user = user or ""
            cfg.password = pwd or ""
            cfg.database = inst.get('database') or 'admin'
            uri = cfg.build_uri()
            kwargs = cfg.build_client_kwargs()
            from pymongo import MongoClient
            client = MongoClient(uri, **kwargs)
            try:
                db = client[database]
                try:
                    tables = db.list_collection_names(filter={'type': 'standard'})
                    views = db.list_collection_names(filter={'type': 'view'})
                except Exception:
                    # 老版本 pymongo 不识别 filter 参数，退化为列出全部集合
                    tables = db.list_collection_names()
                    views = []
            finally:
                client.close()
        elif db_type == 'clickhouse':
            from plugins.available.clickhouse_jdbc.main_plugin import get_connection
            _db_safe = str(database).replace("'", "''")
            conn = get_connection(host, int(port), user, pwd, database=database or 'default')
            try:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT name, engine FROM system.tables "
                    f"WHERE database = '{_db_safe}' ORDER BY name"
                )
                for name, engine in cur.fetchall():
                    if 'View' in (engine or ''):
                        views.append(name)
                    else:
                        tables.append(name)
                cur.close()
            finally:
                conn.close()
        elif db_type == 'redis':
            import redis
            _db_idx = int(database) if str(database).isdigit() else int(inst.get('database') or 0)
            _kw = dict(
                host=host,
                port=int(port) or 6379,
                password=pwd or None,
                db=_db_idx,
                socket_timeout=10,
                socket_connect_timeout=10,
                decode_responses=True,
                encoding_errors='replace',
                protocol=2,
            )
            if user:
                _kw['username'] = user
            r = redis.Redis(**_kw)
            try:
                r.ping()
                _seen = 0
                _limit = 500
                _cursor = 0
                while _seen < _limit:
                    _cursor, _keys = r.scan(cursor=_cursor, count=200)
                    for _k in _keys:
                        if _seen >= _limit:
                            break
                        tables.append(_k)
                        _seen += 1
                    if _cursor == 0:
                        break
                views = []
            finally:
                r.close()
        else:
            return jsonify({'error': f'暂不支持该数据库类型: {db_type}'}), 400

        return jsonify({
            'database': database,
            'db_type':  db_type,
            'tables':   sorted(tables),
            'views':    sorted(views),
        })
    except Exception as e:
        return jsonify({'error': str(e), 'db_type': db_type}), 500


# ══════════════════════════════════════════════════════════════
#  SQL 编辑器 - 执行查询 API
# ══════════════════════════════════════════════════════════════

# 游标存储（key: cursor_id, value: dict with conn, cursor, columns, offset）
_sql_cursors = {}
_SQL_CURSOR_TTL = 300  # 游标超时 5 分钟


def _cleanup_expired_cursors():
    """清理过期的 SQL 游标"""
    global _sql_cursors
    now = time.time()
    expired = [k for k, v in _sql_cursors.items() if now - v.get('created_at', 0) > _SQL_CURSOR_TTL]
    for k in expired:
        try:
            _sql_cursors[k]['cursor'].close()
            _sql_cursors[k]['conn'].close()
        except Exception:
            pass
        del _sql_cursors[k]


import re as _re

# ── SQL 编辑器只读白名单（仅允许查询类命令）────────────────────
_SQL_READONLY_ALLOW = frozenset({
    'SELECT', 'SHOW', 'EXPLAIN', 'WITH', 'DESCRIBE', 'DESC', 'VALUES',
})


def _strip_sql_comments_and_literals(sql):
    """去掉注释与字符串字面量，便于安全切分语句（仅用于静态白名单检查，不改变语义）。"""
    out = []
    i, n = 0, len(sql)
    in_str = None
    while i < n:
        c = sql[i]
        if in_str:
            if c == in_str:
                if i + 1 < n and sql[i + 1] == in_str:  # 转义引号 '' / ""
                    i += 2; continue
                in_str = None
            i += 1; continue
        if c in ("'", '"', '`'):
            in_str = c; out.append(c); i += 1; continue
        if c == '-' and i + 1 < n and sql[i + 1] == '-':  # 行注释 --
            j = sql.find('\n', i); i = n if j == -1 else j; continue
        if c == '#':  # MySQL 行注释 #
            j = sql.find('\n', i); i = n if j == -1 else j; continue
        if c == '/' and i + 1 < n and sql[i + 1] == '*':  # 块注释 /* */
            j = sql.find('*/', i + 2); i = n if j == -1 else j + 2; continue
        out.append(c); i += 1
    return ''.join(out)


def _assert_readonly_sql(sql):
    """校验 SQL 仅含只读查询命令；否则抛出 ValueError（含拒绝原因）。

    静态白名单：剥离注释/字符串后按分号切分，每条语句首关键词必须命中白名单。
    任意一条非只读语句（含注入的第二条 DROP/DELETE 等）都会被整体拒绝。
    """
    cleaned = _strip_sql_comments_and_literals(sql)
    stmts = [s.strip() for s in cleaned.split(';') if s.strip()]
    if not stmts:
        raise ValueError('未检测到有效 SQL 语句')
    for idx, st in enumerate(stmts, 1):
        m = _re.match(r'\w+', st)
        if not m:
            raise ValueError(f'第 {idx} 条语句无法识别，已拒绝执行（只读模式）')
        lead = m.group(0).upper()
        if lead not in _SQL_READONLY_ALLOW:
            raise ValueError(
                f'只读模式：不允许执行「{lead}」类命令（仅允许 '
                f'SELECT / SHOW / EXPLAIN / WITH / DESCRIBE / VALUES 等查询命令）'
            )
    return True


# ── Redis 只读命令管控（仅允许查询类，禁止写/删除/管理类）──────
_REDIS_WRITE_COMMANDS = frozenset({
    # 键/删除
    'DEL', 'UNLINK', 'FLUSHALL', 'FLUSHDB', 'SWAPDB', 'MOVE', 'COPY', 'RESTORE', 'MIGRATE',
    # 字符串写
    'SET', 'SETEX', 'SETNX', 'PSETEX', 'GETSET', 'GETEX', 'GETDEL', 'MSET', 'MSETNX',
    'APPEND', 'INCR', 'INCRBY', 'INCRBYFLOAT', 'DECR', 'DECRBY', 'SETBIT', 'SETRANGE',
    'BITFIELD', 'BITOP',
    # 过期
    'EXPIRE', 'EXPIREAT', 'PEXPIRE', 'PEXPIREAT', 'PERSIST',
    # 重命名
    'RENAME', 'RENAMENX',
    # List
    'LPUSH', 'LPUSHX', 'RPUSH', 'RPUSHX', 'LPOP', 'RPOP', 'RPOPLPUSH', 'LINSERT',
    'LSET', 'LTRIM', 'LMOVE', 'BLMOVE', 'BLPOP', 'BRPOP', 'BRPOPLPUSH',
    # Set
    'SADD', 'SREM', 'SPOP', 'SMOVE', 'SDIFFSTORE', 'SINTERSTORE', 'SUNIONSTORE',
    # Sorted Set
    'ZADD', 'ZREM', 'ZINCRBY', 'ZPOPMIN', 'ZPOPMAX', 'ZINTERSTORE', 'ZUNIONSTORE',
    'ZDIFFSTORE', 'ZRANGESTORE',
    # Hash
    'HSET', 'HSETNX', 'HMSET', 'HDEL', 'HINCRBY', 'HINCRBYFLOAT',
    # Stream
    'XADD', 'XDEL', 'XTRIM', 'XGROUP', 'XACK', 'XCLAIM', 'XAUTOCLAIM', 'XSETID',
    # 脚本/函数（可写）
    'EVAL', 'EVALSHA', 'FCALL', 'FUNCTION', 'SCRIPT',
    # 地理/聚合写
    'GEOADD', 'GEORADIUS', 'GEORADIUSBYMEMBER', 'GEOSEARCHSTORE',
    'PFADD', 'PFMERGE', 'SORT',
    # 管理/危险
    'CLIENT', 'CONFIG', 'DEBUG', 'SHUTDOWN', 'SAVE', 'BGSAVE', 'BGREWRITEAOF',
    'REPLICAOF', 'SLAVEOF', 'FAILOVER', 'RESET', 'ACL', 'MODULE', 'CLUSTER',
})


def _split_redis_command(sql):
    """将单行 Redis 命令切分为参数列表（兼容引号）。"""
    import shlex
    try:
        return shlex.split(sql)
    except ValueError:
        return sql.split()


def _format_redis_value(v, _depth=0):
    """将 redis-py 返回（多为 bytes/嵌套）转为可展示字符串。"""
    if isinstance(v, bytes):
        try:
            return v.decode('utf-8', 'replace')
        except Exception:
            return repr(v)
    if isinstance(v, (list, tuple)):
        if _depth > 4:
            return '[...]'
        return '[' + ', '.join(_format_redis_value(x, _depth + 1) for x in v) + ']'
    if isinstance(v, dict):
        if _depth > 4:
            return '{...}'
        return '{' + ', '.join(
            f'{_format_redis_value(k, _depth + 1)}: {_format_redis_value(val, _depth + 1)}'
            for k, val in v.items()
        ) + '}'
    if v is None:
        return '(nil)'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    return str(v)


@app.route('/api/execute_sql', methods=['POST'])
def api_execute_sql():
    """
    SQL 编辑器执行查询
    参数:
        - instance_id: 数据源 ID
        - sql: SQL 语句（初次执行时提供）
        - database: 数据库名（可选）
        - cursor_id: 游标 ID（翻页时提供，无需 sql）
    """
    # 清理过期游标
    _cleanup_expired_cursors()

    data = request.get_json()
    cursor_id = data.get('cursor_id')

    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
    except ImportError:
        return jsonify({'error': 'Pro 模块未安装'}), 500

    # ── 游标翻页 ──────────────────────────────────────────────
    if cursor_id and cursor_id in _sql_cursors:
        cur_info = _sql_cursors[cursor_id]
        cur_info['created_at'] = time.time()  # 刷新过期时间
        try:
            cursor = cur_info['cursor']
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200
            new_cursor_id = cursor_id if has_more else None
            return jsonify({
                'columns': cur_info['columns'],
                'rows': rows,
                'cursor_id': new_cursor_id,
                'has_more': has_more,
                'row_count': len(rows)
            })
        except Exception as e:
            # 游标失效
            try:
                cur_info['cursor'].close()
                cur_info['conn'].close()
            except Exception:
                pass
            _sql_cursors.pop(cursor_id, None)
            return jsonify({'error': f'游标已失效: {e}'}), 400

    # ── 新查询 ────────────────────────────────────────────────
    instance_id = data.get('instance_id', '')
    sql = data.get('sql', '').strip()
    database = data.get('database', '').strip()

    if not instance_id:
        return jsonify({'error': '数据源 ID 不能为空'}), 400
    if not sql:
        return jsonify({'error': 'SQL 不能为空'}), 400

    db_info = im.get_instance_decrypted(instance_id)
    if not db_info:
        return jsonify({'error': '数据源不存在'}), 404

    raw_db_type = (db_info.get('db_type', '') or '').lower()
    db_type = raw_db_type.replace('oracle_full', 'oracle').replace('_jdbc', '')
    if db_type == 'pg':
        db_type = 'postgresql'
    host = db_info.get('host', '')
    port = int(db_info.get('port', 3306))
    user = db_info.get('user', '')
    pwd = db_info.get('password') or ''

    try:
        conn = None
        cursor = None
        if db_type in ('redis', 'redis-cluster'):
            # ── Redis：仅允许只读命令 ────────────────────────────────
            _tokens = _split_redis_command(sql)
            if not _tokens:
                return jsonify({'error': '命令不能为空'}), 400
            _cmd = _tokens[0].upper()
            if _cmd in _REDIS_WRITE_COMMANDS:
                return jsonify({
                    'error': f'只读模式：不允许执行「{_cmd}」写/删除/管理类命令'
                }), 403
            _db_raw = str(db_info.get('database') or '0')
            _db_idx = int(_db_raw) if _db_raw.isdigit() else 0
            _kw = dict(
                host=host, port=int(port) or 6379, password=pwd or None,
                db=_db_idx, socket_timeout=10, socket_connect_timeout=10,
                decode_responses=False, encoding_errors='replace', protocol=2,
            )
            if user:
                _kw['username'] = user
            if db_type == 'redis-cluster':
                from redis.cluster import RedisCluster
                _r = RedisCluster(**_kw)
            else:
                import redis
                _r = redis.Redis(**_kw)
            try:
                _raw = _r.execute_command(*_tokens)
            finally:
                try:
                    _r.close()
                except Exception:
                    pass
            _val = _format_redis_value(_raw)
            if len(_val) > 20000:
                _val = _val[:20000] + ' ...(结果已截断)'
            return jsonify({
                'columns': ['command', 'result'],
                'rows': [[sql, _val]],
                'row_count': 1, 'has_more': False,
            })

        # ── 关系型数据库：强制只读模式，禁止 DELETE/UPDATE/INSERT/DROP/ALTER 等写与 DDL ──
        try:
            _assert_readonly_sql(sql)
        except ValueError as e:
            return jsonify({'error': str(e)}), 403

        if db_type in ('mysql', 'tidb', 'mariadb', 'oceanbase', 'tdsqlc_mysql'):
            import pymysql
            db_name = database or 'INFORMATION_SCHEMA'
            conn = pymysql.connect(
                host=host, port=port, user=user, password=pwd,
                database=db_name, charset='utf8mb4', connect_timeout=10
            )
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type in ('postgresql', 'ivorysql', 'halodb', 'kingbase', 'hgdb'):
            import psycopg2
            db_name = database or ('highgo' if db_type == 'hgdb' else ('ivorysql' if db_type == 'ivorysql' else ('halo' if db_type == 'halodb' else 'postgres')))
            conn = psycopg2.connect(
                host=host, port=port, user=user, password=pwd,
                dbname=db_name, connect_timeout=10
            )
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'oracle':
            if raw_db_type == 'oracle_jdbc':
                # 隔离子进程执行（主进程启 JVM 会冻结整个 gevent Web UI）
                _r = run_jdbc_editor_subprocess('oracle_jdbc', db_info, 'query',
                                                database=database, sql=sql)
                if not _r.get('ok'):
                    return jsonify({'error': _r.get('error') or 'JDBC 子进程执行失败'}), 500
                _cols = _r.get('columns') or []
                _rows = _r.get('rows') or []
                if not _cols:
                    return jsonify({'columns': [], 'rows': [], 'message': '执行成功', 'row_count': 0})
                return jsonify({
                    'columns': _cols, 'rows': _rows,
                    'cursor_id': None, 'has_more': bool(_r.get('has_more')),
                    'row_count': len(_rows),
                })
            else:
                import oracledb
                svc = db_info.get('service_name', '') or ''
                sid = db_info.get('sid', '') or ''
                if svc:
                    dsn = oracledb.makedsn(host=host, port=int(port), service_name=svc)
                elif sid:
                    dsn = oracledb.makedsn(host=host, port=int(port), sid=sid)
                else:
                    dsn = f"{host}:{port}/orcl"
                sysdba = db_info.get('sysdba', False)
                conn = _connect_oracle_thick_fallback(user, pwd, dsn, sysdba=sysdba)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'sqlserver':
            conn_str = _build_sqlserver_conn_str(host, port, user, pwd, database=database, timeout=10)
            import pyodbc
            conn = pyodbc.connect(conn_str)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [col[0] for col in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'dm':
            import dmPython
            conn = dmPython.connect(user=user, password=pwd, server=host, port=port)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'yashandb':
            import yasdb
            conn = yasdb.connect(host=host, port=int(port), user=user, password=pwd)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'db2':
            from plugins.available.db2_jdbc.main_plugin import get_connection
            db_name = database or 'testdb'
            conn = get_connection(host, port, user, pwd, database=db_name)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        elif db_type == 'clickhouse':
            from plugins.available.clickhouse_jdbc.main_plugin import get_connection
            db_name = database or 'default'
            conn = get_connection(host, int(port), user, pwd, database=db_name)
            cursor = conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(200)
            has_more = len(rows) >= 200

        else:
            return jsonify({'error': f'不支持的数据库类型: {db_type}'}), 400

        # 判断是否为 SELECT 查询（有列描述说明是查询）
        if not columns:
            # DDL/DML，执行成功但没有返回结果集
            if conn:
                conn.commit()
                cursor.close()
                conn.close()
            return jsonify({'columns': [], 'rows': [], 'message': '执行成功', 'row_count': 0})

        # 构建结果
        row_dicts = []
        for row in rows:
            if isinstance(row, dict):
                row_dicts.append([row.get(c) for c in columns])
            else:
                row_dicts.append(list(row))

        total_count = len(row_dicts)
        new_cursor_id = None
        if has_more:
            new_cursor_id = str(uuid.uuid4())
            _sql_cursors[new_cursor_id] = {
                'conn': conn,
                'cursor': cursor,
                'columns': columns,
                'created_at': time.time()
            }
        else:
            cursor.close()
            conn.close()

        return jsonify({
            'columns': columns,
            'rows': row_dicts,
            'cursor_id': new_cursor_id,
            'has_more': has_more,
            'row_count': total_count
        })

    except Exception as e:
        # 清理连接
        try:
            if cursor:
                cursor.close()
        except Exception:
            pass
        try:
            if conn:
                conn.close()
        except Exception:
            pass
        return jsonify({'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
#  Pro 规则管理 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/pro/rules', methods=['GET'])
def api_pro_rules():
    """获取规则列表"""
    try:
        from modules.pro.rule_engine import get_rule_engine
        db_type = request.args.get('db_type', None)
        engine = get_rule_engine()
        rules = engine.list_rules(db_type)
        return jsonify({'ok': True, 'rules': rules})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/rules', methods=['POST'])
def api_pro_rules_add():
    """新增自定义规则"""
    try:
        from modules.pro.rule_engine import get_rule_engine
        data = request.get_json()
        engine = get_rule_engine()
        rule_id = data.get('id', '')
        if not rule_id:
            return jsonify({'ok': False, 'error': '规则 ID 不能为空'})
        ok = engine.save_custom_rule(data)
        if ok:
            return jsonify({'ok': True, 'message': '规则已保存'})
        return jsonify({'ok': False, 'error': '保存失败'})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/rules/<rule_id>', methods=['DELETE'])
def api_pro_rules_delete(rule_id):
    """删除自定义规则"""
    try:
        from modules.pro.rule_engine import get_rule_engine
        engine = get_rule_engine()
        ok = engine.delete_custom_rule(rule_id)
        if ok:
            return jsonify({'ok': True, 'message': '规则已删除'})
        return jsonify({'ok': False, 'error': '规则不存在'})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/rules/<rule_id>/toggle', methods=['POST'])
def api_pro_rules_toggle(rule_id):
    """启用/禁用规则（真正的切换：取反当前状态）"""
    try:
        from modules.pro.rule_engine import get_rule_engine
        engine = get_rule_engine()
        # 先查当前状态，再取反
        rule = engine.get_rule(rule_id)
        if rule is None:
            return jsonify({'ok': False, 'error': '规则不存在'}), 404
        new_enabled = not rule.get('enabled', False)
        engine.toggle_rule(rule_id, new_enabled)
        return jsonify({'ok': True, 'enabled': new_enabled, 'message': '设置已保存'})
    except ImportError as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
#  备份管理 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/pro/backup/run', methods=['POST'])
def api_pro_backup_run():
    """执行备份"""
    try:
        from modules.pro.backup import get_backup_manager
        from modules.pro.instance_manager import _looks_like_encrypted_pwd
        data = request.get_json()
        conn_info = data.get('conn_info', {})
        pwd = conn_info.get('password', '')

        # 诊断信息（密文识别复用 instance_manager 的准确判定，
        # 旧的 "len>50 且含 = 且含 /" 启发式会漏判不含 '/' 的密文）
        diag = {
            'password_length': len(pwd),
            'password_masked': (pwd[:2] + '***') if pwd else '(empty)',
            'likely_encrypted': _looks_like_encrypted_pwd(pwd),
        }

        bm = get_backup_manager()
        result = bm.backup(
            instance_id=data.get('instance_id', ''),
            db_type=data.get('db_type', ''),
            conn_info=conn_info,
            backup_type=data.get('backup_type', 'full'),
            databases=data.get('databases', None),
            tables=data.get('tables', None),
            instance_name=data.get('instance_name', ''),
        )
        resp = {'ok': result.success, 'message': result.message,
                'result': result.to_dict()}
        if not result.success:
            resp['diagnostic'] = diag
            # 附加 raw 输出用于诊断
            raw = result.to_dict()
            if raw.get('message') and 'mysql:' in raw.get('message', ''):
                resp['diagnostic']['mysql_ok'] = True
            resp['cmd_hint'] = (
                f"docker exec {conn_info.get('docker',{}).get('container','?')} "
                f"mysql -hlocalhost -P3306 -u{conn_info.get('user','?')} "
                f"-p*** -e 'SHOW DATABASES' -- 在宿主机执行验证"
            ) if conn_info.get('exec_mode') == 'docker' else None
        return jsonify(resp)
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/list', methods=['GET'])
def api_pro_backup_list():
    """备份文件列表"""
    try:
        from modules.pro.backup import get_backup_manager
        instance_id = request.args.get('instance_id', '')
        db_type = request.args.get('db_type', '')
        bm = get_backup_manager()
        backups = bm.list_backups(instance_id, db_type)
        return jsonify({'ok': True, 'backups': backups})
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/delete', methods=['POST'])
def api_pro_backup_delete():
    """删除备份"""
    try:
        data = request.get_json()
        timestamp = data.get('timestamp', '')
        instance_id = data.get('instance_id', '')
        import shutil
        path = os.path.join("backups", instance_id, timestamp)
        if os.path.exists(path):
            shutil.rmtree(path, ignore_errors=True)
            return jsonify({'ok': True, 'message': '已删除'})
        return jsonify({'ok': False, 'error': '备份不存在'}), 404
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/restore', methods=['POST'])
def api_pro_backup_restore():
    """恢复备份"""
    try:
        from modules.pro.backup import get_backup_manager
        data = request.get_json()
        bm = get_backup_manager()
        # 解析相对路径为绝对路径
        backup_file = data.get('backup_file', '')
        if backup_file and not os.path.isabs(backup_file):
            backup_file = os.path.join("backups", backup_file)
        result = bm.restore(
            backup_file=backup_file,
            db_type=data.get('db_type', ''),
            conn_info=data.get('conn_info', {}),
            target_db=data.get('target_db', None),
        )
        return jsonify({'ok': result.success, 'message': result.message})
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/history', methods=['GET'])
def api_pro_backup_history():
    """备份历史记录"""
    try:
        from modules.pro.backup import get_backup_manager
        instance_id = request.args.get('instance_id', None)
        limit = int(request.args.get('limit', 50))
        bm = get_backup_manager()
        history = bm.get_history(instance_id, limit)
        return jsonify({'ok': True, 'history': history})
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/statistics', methods=['GET'])
def api_pro_backup_statistics():
    """备份统计"""
    try:
        from modules.pro.backup import get_backup_manager
        bm = get_backup_manager()
        stats = bm.get_statistics()
        return jsonify({'ok': True, 'statistics': stats})
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/files', methods=['GET'])
def api_pro_backup_files():
    """获取磁盘上的备份文件列表"""
    try:
        instance_id = request.args.get('instance_id', '')
        db_type = request.args.get('db_type', '')
        from modules.pro.backup import get_backup_manager
        bm = get_backup_manager()
        backups = bm.list_backups(instance_id, db_type)
        return jsonify({'ok': True, 'backups': backups})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/download/<path:filepath>', methods=['GET'])
def api_pro_backup_download(filepath):
    """下载备份文件"""
    try:
        import os
        # 安全检查：限制在 backups 目录内
        full_path = os.path.abspath(os.path.join("backups", filepath))
        if not full_path.startswith(os.path.abspath("backups")):
            return jsonify({'ok': False, 'error': '非法路径'}), 403
        if not os.path.exists(full_path):
            return jsonify({'ok': False, 'error': '文件不存在'}), 404
        from flask import send_file
        return send_file(full_path, as_attachment=True)
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500
def api_pro_backup_config():
    """备份配置"""
    try:
        from modules.pro.backup import get_backup_manager
        bm = get_backup_manager()
        if request.method == 'GET':
            return jsonify({'ok': True, 'config': bm.config})
        else:
            data = request.get_json()
            bm.save_config(data)
            return jsonify({'ok': True, 'message': '配置已保存'})
    except ImportError as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': 'Pro 模块加载失败: ' + str(e)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/history/<int:record_id>', methods=['DELETE'])
def api_pro_backup_history_delete(record_id):
    """删除备份历史记录"""
    try:
        import sqlite3
        db_file = str(paths.PRO_DATA_DIR / "backup_history.db")
        conn = sqlite3.connect(db_file)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM backup_history WHERE id=?", (record_id,))
        conn.commit()
        conn.close()
        return jsonify({'ok': True, 'message': '已删除'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/pro/backup/docker-containers', methods=['GET'])
def api_pro_backup_docker_containers():
    """获取运行中的 Docker 容器列表"""
    try:
        import subprocess, json
        result = subprocess.run(
            ["docker", "ps", "--format", "{{json .}}"],
            capture_output=True, text=True, timeout=10,
            encoding="utf-8", errors="replace"
        )
        if result.returncode != 0:
            return jsonify({'ok': False, 'error': 'Docker 未运行或未安装'})
        out = result.stdout or ""
        containers = []
        for line in out.strip().split("\n"):
            if not line:
                continue
            try:
                c = json.loads(line)
                name = c.get("Names", "")
                image = c.get("Image", "")
                containers.append({"name": name, "image": image})
            except Exception:
                pass
        return jsonify({'ok': True, 'containers': containers})
    except FileNotFoundError:
        return jsonify({'ok': False, 'error': 'Docker 未安装'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════
#  SQL 执行 API（一键修复）
# ══════════════════════════════════════════════════════════════

# SQL 执行日志表（记录所有执行操作）
_SQL_EXEC_LOG_TABLE_CREATED = False

def _ensure_sql_exec_log_table():
    """确保 SQL 执行日志表存在"""
    global _SQL_EXEC_LOG_TABLE_CREATED
    if _SQL_EXEC_LOG_TABLE_CREATED:
        return

    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        # 使用 pro.db
        db_path = str(paths.PRO_DATA_DIR / 'pro.db')
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sql_execution_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                datasource_id TEXT NOT NULL,
                datasource_name TEXT,
                sql_text TEXT NOT NULL,
                affected_rows INTEGER DEFAULT 0,
                execution_time REAL,
                status TEXT DEFAULT 'success',
                error_message TEXT,
                executed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                client_ip TEXT
            )
        """)
        conn.commit()
        conn.close()
        _SQL_EXEC_LOG_TABLE_CREATED = True
    except Exception as e:
        print(f"[SQL Exec Log] 创建日志表失败: {e}")


def _log_sql_execution(datasource_id: str, datasource_name: str, sql: str,
                       affected: int, exec_time: float, status: str,
                       error: str = None):
    """记录 SQL 执行日志"""
    _ensure_sql_exec_log_table()

    try:
        db_path = str(paths.PRO_DATA_DIR / 'pro.db')
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO sql_execution_log
            (datasource_id, datasource_name, sql_text, affected_rows,
             execution_time, status, error_message, client_ip)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (datasource_id, datasource_name, sql, affected, exec_time,
              status, error, request.remote_addr if request else 'unknown'))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[SQL Exec Log] 记录日志失败: {e}")


def _translate_error(error_msg: str, db_type: str) -> str:
    """
    将数据库原始错误转换为友好中文提示
    """
    error_lower = error_msg.lower()

    # MySQL 常见错误
    if db_type in ('mysql', 'tidb'):
        # Unknown thread id
        if 'unknown thread id' in error_lower:
            return '该线程不存在或已结束，无需 KILL'
        # 外键约束
        if 'cannot delete' in error_lower or 'foreign key constraint' in error_lower:
            return '无法删除：该记录被其他数据引用，请先删除关联数据'
        if 'cannot add' in error_lower and 'foreign key constraint' in error_lower:
            return '无法添加：关联数据不存在'
        # 权限不足
        if 'access denied' in error_lower:
            return '权限不足，请使用有权限的用户连接'
        # 连接错误
        if 'connect' in error_lower and ('timeout' in error_lower or 'refused' in error_lower):
            return '无法连接到数据库，请检查连接信息'
        # 语法错误
        if 'syntax' in error_lower:
            return f'SQL 语法错误：{error_msg}'

    # PostgreSQL 常见错误
    elif db_type in ('postgresql', 'pg'):
        if 'permission denied' in error_lower:
            return '权限不足，请使用有权限的用户操作'
        if 'connection' in error_lower and ('timeout' in error_lower or 'refused' in error_lower):
            return '无法连接到数据库，请检查连接信息'
        if 'syntax error' in error_lower:
            return f'SQL 语法错误：{error_msg}'
        if 'foreign key constraint' in error_lower:
            return '无法操作：该记录被其他数据引用'

    # Oracle 常见错误
    elif db_type in ('oracle',):
        if 'ora-00054' in error_lower:
            return '资源正忙，该对象被锁定了'
        if 'ora-00001' in error_lower:
            return '唯一约束冲突，数据已存在'
        if 'ora-00942' in error_lower:
            return '表或视图不存在'
        if 'ora-01031' in error_lower:
            return '权限不足'
        if 'connection' in error_lower:
            return '无法连接到数据库，请检查连接信息'

    # SQL Server 常见错误
    elif db_type == 'sqlserver':
        if 'permission' in error_lower:
            return '权限不足，请使用有权限的用户操作'
        if 'connection' in error_lower:
            return '无法连接到数据库，请检查连接信息'
        if 'syntax' in error_lower:
            return f'SQL 语法错误：{error_msg}'

    # DM 达梦数据库
    elif db_type == 'dm':
        if 'permission denied' in error_lower:
            return '权限不足，请使用有权限的用户操作'
        if 'connection' in error_lower:
            return '无法连接到数据库，请检查连接信息'
        if 'syntax error' in error_lower:
            return f'SQL 语法错误：{error_msg}'

    # 默认返回原始错误
    return error_msg


def _detect_dangerous_sql(sql: str) -> tuple:
    """
    检测危险 SQL 操作
    返回: (is_dangerous: bool, warning_message: str)
    """
    sql_upper = sql.upper().strip()

    # 危险操作关键词
    dangerous_keywords = {
        'DROP': '删除对象（表/库/索引等）',
        'TRUNCATE': '清空表数据',
        'DELETE': '删除数据',
        'GRANT': '授权操作',
        'REVOKE': '撤销权限',
        'ALTER USER': '修改用户',
        'DROP USER': '删除用户',
        'SHUTDOWN': '关闭数据库',
    }

    for keyword, desc in dangerous_keywords.items():
        # 检查是否包含关键词（避免误判，要求前面不是字母）
        pattern = r'(^|\W)' + keyword.replace(' ', r'\s+') + r'(\W|$)'
        if re.search(pattern, sql_upper):
            return True, f'检测到危险操作: {keyword}（{desc}）'

    return False, ''


@app.route('/api/inspection/execute-sql', methods=['POST'])
def api_inspection_execute_sql():
    """
    执行修复 SQL
    参数:
        - datasource_id: 数据源 ID
        - sql: 要执行的 SQL
        - confirm: 是否已确认危险操作（可选）
    """
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
    except ImportError:
        return jsonify({'ok': False, 'error': 'Pro 模块未安装'})

    data = request.get_json()
    datasource_id = data.get('datasource_id', '')
    sql = data.get('sql', '').strip()
    confirm = data.get('confirm', False)

    # 1. 参数校验
    if not datasource_id:
        return jsonify({'ok': False, 'error': '数据源 ID 不能为空'})
    if not sql:
        return jsonify({'ok': False, 'error': 'SQL 不能为空'})

    # 2. 危险操作检测
    is_dangerous, warning_msg = _detect_dangerous_sql(sql)
    if is_dangerous and not confirm:
        return jsonify({
            'ok': False,
            'need_confirm': True,
            'warning': warning_msg + '，请确认是否继续执行。'
        })

    # 3. 获取数据源连接信息
    db_info = im.get_instance_decrypted(datasource_id)
    if not db_info:
        return jsonify({'ok': False, 'error': '数据源不存在'})

    raw_db_type = db_info.get('db_type', '').lower()
    db_type = raw_db_type.replace('oracle_full', 'oracle').replace('_jdbc', '')
    datasource_name = db_info.get('name', datasource_id)

    # 4. 执行 SQL
    start_time = time.time()
    affected = 0
    status = 'success'
    error_msg = None

    try:
        def _split_sql(sql_str):
            """按分号拆分为单条语句，跳过空语句"""
            parts = sql_str.split(';')
            result = []
            for p in parts:
                p = p.strip()
                if p:
                    result.append(p)
            return result

        if db_type in ('mysql', 'tidb', 'mariadb', 'oceanbase', 'tdsqlc_mysql'):
            import pymysql
            conn = pymysql.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 3306)),
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                charset='utf8mb4',
                connect_timeout=10
            )
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type in ('postgresql', 'pg', 'ivorysql', 'halodb'):
            import psycopg2
            conn = psycopg2.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 5432)),
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                database=db_info.get('database', 'postgres'),
                connect_timeout=10
            )
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'oracle':
            if raw_db_type == 'oracle_jdbc':
                # 隔离子进程执行（主进程启 JVM 会冻结整个 gevent Web UI）
                _r = run_jdbc_editor_subprocess('oracle_jdbc', db_info, 'execute', sql=sql)
                if not _r.get('ok'):
                    raise RuntimeError(_r.get('error') or 'JDBC 子进程执行失败')
                affected = int(_r.get('affected') or 0)
                cursor = None
                conn = None
            else:
                import oracledb as _od
                host_o = db_info.get('host')
                port_o = db_info.get('port', 1521)
                svc_o = db_info.get('service_name') or 'orcl'
                dsn_o = _od.makedsn(host_o, port_o, service_name=svc_o) if host_o and port_o else db_info.get('service_name', '')
                sysdba_o = db_info.get('sysdba', False)
                conn = _connect_oracle_thick_fallback(db_info.get('user', ''), db_info.get('password', ''), dsn_o, sysdba=sysdba_o)
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'sqlserver':
            conn_str = _build_sqlserver_conn_str(
                db_info.get('host'), db_info.get('port'),
                db_info.get('user'), db_info.get('password'),
                database='master', timeout=30
            )
            import pyodbc
            conn = pyodbc.connect(conn_str)
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'dm':
            import dmPython
            conn = dmPython.connect(
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                server=db_info.get('host', ''),
                port=int(db_info.get('port', 5236))
            )
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'yashandb':
            import yasdb
            conn = yasdb.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 1688)),
                user=db_info.get('user', ''),
                password=db_info.get('password', '')
            )
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'db2':
            from plugins.available.db2_jdbc.main_plugin import get_connection
            conn = get_connection(
                db_info.get('host', ''), db_info.get('port'),
                db_info.get('user', ''), db_info.get('password', ''),
                database=db_info.get('database', ''))
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        elif db_type == 'clickhouse':
            from plugins.available.clickhouse_jdbc.main_plugin import get_connection
            conn = get_connection(
                db_info.get('host', ''), db_info.get('port'),
                db_info.get('user', ''), db_info.get('password', ''),
                database=db_info.get('database', '') or 'default')
            cursor = conn.cursor()
            statements = _split_sql(sql)
            total_affected = 0
            for stmt in statements:
                cursor.execute(stmt)
                total_affected += cursor.rowcount
            conn.commit()
            affected = total_affected
            cursor.close()
            conn.close()

        else:
            return jsonify({'ok': False, 'error': f'不支持的数据库类型: {db_type}'})

        exec_time = time.time() - start_time

        # 5. 记录执行日志
        _log_sql_execution(datasource_id, datasource_name, sql, affected, exec_time, status)

        return jsonify({
            'ok': True,
            'affected': affected,
            'exec_time': round(exec_time, 2),
            'message': f'执行成功，影响 {affected} 行'
        })

    except Exception as e:
        exec_time = time.time() - start_time
        status = 'failed'
        error_msg = str(e)

        # 转换为友好错误提示
        friendly_msg = _translate_error(error_msg, db_type)

        # 记录失败日志
        _log_sql_execution(datasource_id, datasource_name, sql, affected, exec_time, status, error_msg)

        return jsonify({'ok': False, 'error': friendly_msg})


@app.route('/api/inspection/sql-logs', methods=['GET'])
def api_inspection_sql_logs():
    """获取 SQL 执行日志"""
    try:
        db_path = str(paths.PRO_DATA_DIR / 'pro.db')
        if not os.path.exists(db_path):
            return jsonify({'ok': True, 'logs': []})

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, datasource_id, datasource_name, sql_text, affected_rows,
                   execution_time, status, error_message, executed_at, client_ip
            FROM sql_execution_log
            ORDER BY executed_at DESC
            LIMIT 100
        """)
        rows = cursor.fetchall()
        conn.close()

        logs = []
        for row in rows:
            logs.append({
                'id': row[0],
                'datasource_id': row[1],
                'datasource_name': row[2],
                'sql_text': row[3],
                'affected_rows': row[4],
                'execution_time': row[5],
                'status': row[6],
                'error_message': row[7],
                'executed_at': row[8],
                'client_ip': row[9]
            })

        return jsonify({'ok': True, 'logs': logs})

    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/loghub')
def api_loghub():
    """获取带分类标签的运行日志（供「运行日志」页按分类过滤）。

    查询参数：
      - categories: 逗号分隔的分类 key，如 inspection,monitor；缺省=全部
      - levels:     逗号分隔的级别（大写），如 INFO,ERROR；含 ALL/缺省=全部
      - search:     关键字子串（不区分大小写）
      - limit:      返回条数上限（默认 500）
    """
    try:
        from modules.loghub import query_logs, get_categories
        cats = request.args.get('categories')
        levels = request.args.get('levels')
        search = request.args.get('search')
        limit = request.args.get('limit', 500, type=int)
        category_list = [c for c in cats.split(',') if c] if cats else None
        level_list = [l for l in levels.split(',') if l] if levels else None
        logs = query_logs(categories=category_list, levels=level_list,
                          limit=limit, search=search, reverse=True)
        return jsonify({'ok': True, 'logs': logs, 'categories': get_categories()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})


# ══════════════════════════════════════════════════════════════
#  AI 聊天巡检 API
# ══════════════════════════════════════════════════════════════

def _load_ai_config():
    """加载 AI 配置"""
    cfg_path = paths.DBC_CONFIG_PATH
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            return json.load(f).get('ai', {})
    return {
        'backend': 'ollama',
        'online_enabled': False,
        'online_backend': 'openai',
        'api_key': '',
        'api_url': 'http://localhost:11434',
        'online_api_url': 'https://api.openai.com/v1',
        'online_model': 'gpt-4o-mini',
        'model': 'qwen3:8b',
        'timeout': 600
    }


def _call_llm(prompt: str, system: str = '', stream_callback=None) -> str:
    """调用 LLM API 生成文本（支持 Ollama 和 OpenAI 协议兼容的远程模型）
    
    Args:
        stream_callback: 流式回调函数，接收 chunk 字符串。如果提供，则流式输出
    """
    cfg = _load_ai_config()
    backend = cfg.get('backend', 'ollama')
    timeout = int(cfg.get('timeout', 600))
    # 在线模型已启用时，优先走在线后端（online_enabled 开关生效）
    if cfg.get('online_enabled', False) and backend != 'openai':
        backend = cfg.get('online_backend', 'openai')

    if backend == 'ollama':
        return _call_llm_ollama(cfg, prompt, system, timeout, stream_callback)
    elif backend == 'openai':
        online_enabled = cfg.get('online_enabled', False)
        if not online_enabled:
            return '[在线模型未启用，请在 AI 设置中开启"启用在线模型"]'
        return _call_llm_openai(cfg, prompt, system, timeout, stream_callback)
    else:
        return '[AI 后端未启用]'


def _call_llm_ollama(cfg: dict, prompt: str, system: str, timeout: int, stream_callback=None) -> str:
    """调用 Ollama API 生成文本（支持流式）

    Args:
        stream_callback: 流式回调函数，接收 chunk 字符串。如果提供，则返回完整响应；否则逐块调用 callback
    """
    api_url = cfg.get('api_url', 'http://localhost:11434').rstrip('/')
    model = cfg.get('model', 'qwen3:8b')

    # 本机地址归一化为 127.0.0.1，并绕过系统代理直连（见 _ollama_normalize_url）
    api_url = _ollama_normalize_url(api_url)

    url = api_url + '/api/generate'
    payload = {
        'model': model,
        'prompt': prompt,
        'stream': True,  # 改为 True 支持流式
    }
    if system:
        payload['system'] = system

    try:
        import urllib.request
        import http.client

        opener = _ollama_no_proxy_opener()
        if stream_callback:
            parsed_url = urllib.parse.urlparse(url)
            conn = http.client.HTTPConnection(parsed_url.hostname, parsed_url.port or 80, timeout=timeout)
            body = json.dumps(payload).encode('utf-8')
            conn.request('POST', parsed_url.path, body=body, headers={'Content-Type': 'application/json'})
            resp = conn.getresponse()

            full_response = ''
            # 使用缓冲读取替代逐字节读取（更可靠）
            buf = b''
            while True:
                data = resp.read(4096)
                if not data:
                    break
                buf += data
                # 按行切分处理
                while b'\n' in buf:
                    line_bytes, buf = buf.split(b'\n', 1)
                    line = line_bytes.decode('utf-8', errors='ignore').strip()
                    if not line:
                        continue
                    try:
                        jdata = json.loads(line)
                        if 'response' in jdata:
                            ct = jdata['response']
                            if ct:
                                full_response += ct
                                stream_callback(ct)
                        if jdata.get('done', False):
                            conn.close()
                            return full_response.strip()
                    except json.JSONDecodeError:
                        pass
            conn.close()
            # 如果流式读取提前结束但有内容，返回已有内容
            return full_response.strip() if full_response.strip() else ''
        else:
            # 非流式模式（兼容旧代码）
            payload['stream'] = False
            req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                        headers={'Content-Type': 'application/json'})
            with opener.open(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode('utf-8'))
                return result.get('response', '').strip()
    except Exception as e:
        return f'[Ollama 调用失败: {e}]'


def _call_llm_openai(cfg: dict, prompt: str, system: str, timeout: int, stream_callback=None) -> str:
    """调用 OpenAI 协议兼容的远程 API 生成文本（支持流式）
    
    Args:
        stream_callback: 流式回调函数，接收 chunk 字符串
    """
    api_url = cfg.get('online_api_url', 'https://api.openai.com/v1').rstrip('/')
    model = cfg.get('online_model', 'gpt-4o-mini')
    api_key = cfg.get('api_key', '')

    if not api_url.endswith('/v1'):
        if '/v1/' in api_url:
            api_url = api_url[:api_url.index('/v1') + 3]
        else:
            api_url = api_url + '/v1'
    url = api_url + '/chat/completions'

    messages = []
    if system:
        messages.append({'role': 'system', 'content': system})
    messages.append({'role': 'user', 'content': prompt})

    payload = {
        'model': model,
        'messages': messages,
        'temperature': 0.3,
        'stream': stream_callback is not None,  # 流式模式
    }

    try:
        if stream_callback:
            # 流式模式：使用 requests 库（需要安装）
            try:
                import requests
            except ImportError:
                return '[流式模式需要安装 requests 库：pip install requests]'
            
            headers = {'Content-Type': 'application/json'}
            if api_key:
                headers['Authorization'] = f'Bearer {api_key}'
            
            full_response = ''
            with requests.post(url, json=payload, headers=headers, stream=True, timeout=timeout) as r:
                for line in r.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith('data: '):
                            data_str = line[6:]
                            if data_str == '[DONE]':
                                break
                            try:
                                data = json.loads(data_str)
                                choices = data.get('choices', [])
                                if choices:
                                    delta = choices[0].get('delta', {})
                                    chunk = delta.get('content', '')
                                    if chunk:
                                        full_response += chunk
                                        stream_callback(chunk)
                            except json.JSONDecodeError:
                                pass
            return full_response.strip()
        else:
            # 非流式模式（兼容旧代码）
            import urllib.request
            headers = {'Content-Type': 'application/json'}
            if api_key:
                headers['Authorization'] = f'Bearer {api_key}'
            req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                        headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode('utf-8'))
                choices = result.get('choices', [])
                if choices:
                    return choices[0].get('message', {}).get('content', '').strip()
                return ''
    except Exception as e:
        return f'[OpenAI API 调用失败: {e}]'


# ══════════════════════════════════════════════════════════════
#  AI 聊天会话管理 & RAG 问答
# ══════════════════════════════════════════════════════════════

def _get_chat_session(session_id: str) -> list:
    """获取或创建聊天会话历史"""
    if session_id not in _chat_sessions:
        _chat_sessions[session_id] = []
    return _chat_sessions[session_id]


def _add_to_history(session_id: str, role: str, content: str):
    """添加消息到会话历史，超出限制时截断"""
    history = _get_chat_session(session_id)
    history.append({'role': role, 'content': content})
    # 保留最近 N 条
    if len(history) > _CHAT_HISTORY_LIMIT:
        _chat_sessions[session_id] = history[-_CHAT_HISTORY_LIMIT:]


def _clear_chat_session(session_id: str):
    """清空指定会话历史"""
    _chat_sessions.pop(session_id, None)


def _format_conversation_history(session_id: str) -> str:
    """将会话历史格式化为 LLM 可读的对话文本"""
    history = _get_chat_session(session_id)
    if not history:
        return ''
    lines = []
    for msg in history[-10:]:  # 最近 10 条
        role_label = '用户' if msg['role'] == 'user' else 'AI'
        lines.append(f"{role_label}: {msg['content']}")
    return '\n'.join(lines)


def _classify_chat_intent(user_message: str) -> str:
    """
    轻量级意图分类：判断用户问题是「智能诊断」/「启动工作流」/「巡检执行」还是「知识问答」
    返回: 'diagnose' | 'workflow' | 'inspect' | 'qa'
    策略：先关键词匹配，再 fallback 到 LLM
    """
    msg = user_message.strip().lower()

    # 智能诊断关键词（优先于普通巡检，避免与普通巡检混淆）
    diagnose_keywords = [
        '诊断', 'diagnose', '根因分析', '深度诊断', '智能诊断',
        '协同诊断', '多智能体', '多agent', '深度分析', '诊断中心',
    ]
    for kw in diagnose_keywords:
        if kw in msg:
            return 'diagnose'

    # 工作流关键词
    workflow_keywords = [
        '工作流', 'workflow', '编排', '自动化流程', '自动化任务', '执行流程',
    ]
    for kw in workflow_keywords:
        if kw in msg:
            return 'workflow'

    # 具体问题定向分析（如「巡检连接数」「分析一下锁等待」「看下内存使用」）：
    # 主题词 + 意图词双命中即直接走智能诊断中心的定向分析（监控→巡检→只答所问），
    # 而不是全量巡检任务或普通问答。detect_focus_topic 自带广谱词排除
    # （全库/体检/全面…不会误入），确定性规则不依赖 LLM。
    try:
        from modules.intelligence.planner import detect_focus_topic
        if detect_focus_topic(msg):
            return 'diagnose'
    except Exception:
        pass

    # 巡检关键词（已移除 诊断/diagnose，避免与智能诊断中心混淆）
    inspect_keywords = [
        '巡检', '检查', '全库', '完整', '报告',
        'inspect', 'check', 'scan', 'report',
        '连接数', '锁等待', '慢查询',
        'connection', 'lock', 'slow query',
        '启动巡检', '开始巡检', '执行巡检',
        'mysql-', 'pg-', 'oracle-', 'tidb-', 'dm-', 'sqlserver-',
    ]
    if any(kw in msg for kw in inspect_keywords):
        return 'inspect'

    # 问答关键词（数据库知识类 + 上下文查询）
    qa_keywords = [
        # 数据库知识
        '怎么', '如何', '为什么', '是什么', '有哪些', '推荐', '最佳实践',
        '如何优化', '怎么办', '什么原因', '怎么解决',
        'how to', 'what is', 'why', 'best practice', 'recommend',
        '慢查询', '索引', '事务', '锁', '备份', '恢复',
        'innodb', 'buffer pool', 'wal', 'redo', 'undo',
        'vacuum', 'autovacuum', '归档',
        # v2.6.2: 上下文感知类问题
        '当前', '页面', '哪个', '什么页', '在哪里', '选中', '正在',
        '你好', 'hi', 'hello', '帮助', 'help',
    ]
    for kw in qa_keywords:
        if kw in msg:
            return 'qa'

    # 默认：尝试用 LLM 判断
    try:
        cfg = _load_ai_config()
        backend = cfg.get('backend', 'ollama')
        if backend in ('ollama', 'openai'):
            system_prompt = """你是一个意图分类器。用户发来一条消息给数据库巡检助手。
请判断这是「巡检执行」（需要连接数据库执行巡检操作）还是「知识问答」（询问数据库运维知识）。
只输出 inspect 或 qa，不要输出其他内容。"""
            response = _call_llm(user_message, system_prompt)
            if 'qa' in response.lower():
                return 'qa'
        return 'qa'  # v2.6.2: 默认走问答模式，巡检需要明确意图
    except Exception:
        return 'qa'  # v2.6.2: 异常时默认问答，避免误判为巡检报错


def _answer_chat_qa(session_id: str, user_message: str, db_type: str = None, context: dict = None) -> dict:
    """
    基于 RAG 知识库回答数据库运维问题（v2.6.2 支持上下文感知）

    Args:
        context: 前端上下文，包含 page, datasource_id, datasource_name, db_type, sql_content, template_id
    """
    cfg = _load_ai_config()
    backend = cfg.get('backend', 'ollama')
    rag_cfg = cfg.get('rag', {})
    rag_enabled = rag_cfg.get('enabled', True) if isinstance(rag_cfg, dict) else True

    # 检查 AI 后端是否可用
    ai_available = backend in ('ollama', 'openai')
    if backend == 'openai' and not cfg.get('online_enabled', False):
        ai_available = False

    if not ai_available:
        return {
            'ok': True,
            'answer': '💡 AI 后端未启用。请在「AI 诊断」设置中配置 Ollama 或 OpenAI 后端，才能使用知识库问答功能。',
            'rag_used': False,
            'rag_disabled': True,
        }

    # 检查 RAG
    if not rag_enabled:
        return {
            'ok': True,
            'answer': '💡 RAG 知识库未启用。请在「AI 诊断」设置中开启 RAG 知识库功能，以获得基于文档的智能问答。\n\n> 即使未启用知识库，我也可以尝试基于自身知识回答您的问题。',
            'rag_used': False,
            'rag_disabled': True,
        }

    # 尝试 RAG 检索
    rag_context = ''
    rag_used = False
    try:
        from modules.rag import RAGRetriever, VectorStore, OllamaEmbedding, OpenAIEmbedding
        vs = VectorStore()
        stats = vs.get_collection_stats()
        if stats.get('total_chunks', 0) > 0:
            if backend == 'ollama':
                emb = OllamaEmbedding()
            else:
                emb = OpenAIEmbedding(
                    api_url=cfg.get('online_api_url', 'https://api.openai.com/v1'),
                    model=cfg.get('online_model', 'text-embedding-3-small'),
                    api_key=cfg.get('api_key', ''),
                )
            retriever = RAGRetriever(vs, emb)
            rag_context = retriever.retrieve_for_chat(
                user_message, db_type=db_type, top_k=5)
            rag_used = bool(rag_context)
    except Exception:
        pass  # RAG 失败不影响回答

    # 构建 Prompt（v2.6.2：注入上下文）
    system_prompt = """你是 DBCheck 数据库运维智能助手，专门帮助用户解答数据库运维、性能优化、故障排查等方面的问题。

回答规则：
1. 如果知识库中有相关文档，优先参考知识库内容回答
2. 如果没有知识库参考，基于自身知识回答
3. 回答要简洁实用，多给具体建议和命令示例
4. 涉及 SQL 时注明适用的数据库类型
5. 使用 Markdown 格式排版
6. 如果问题与数据库运维无关，礼貌地说明能力范围"""

    # v2.6.2：将上下文注入 system_prompt
    if context:
        ctx_parts = []
        # 优先用中文页面名，fallback 到英文 ID
        page_title = context.get('page_title', '')
        page = context.get('page', '')
        if page_title and page_title != page:
            ctx_parts.append(f'当前页面：{page_title}')
        elif page:
            ctx_parts.append(f'当前页面：{page}')
        ds_name = context.get('datasource_name', '')
        if ds_name:
            ctx_parts.append(f'当前数据源：{ds_name}')
        ctx_db_type = context.get('db_type', '')
        if ctx_db_type:
            ctx_parts.append(f'数据库类型：{ctx_db_type}')
        sql_content = context.get('sql_content', '')
        if sql_content and len(sql_content.strip()) > 0:
            sql_preview = sql_content[:500] + ('...' if len(sql_content) > 500 else '')
            ctx_parts.append(f'当前 SQL 编辑器内容：\n```sql\n{sql_preview}\n```')
        template_id = context.get('template_id', None)
        if template_id:
            ctx_parts.append(f'当前巡检模板 ID：{template_id}')

        if ctx_parts:
            system_prompt += '\n\n## 当前上下文（用户当前正在操作的界面信息）\n' + '\n'.join(ctx_parts) + \
                '\n请根据上下文，给出更贴合用户当前场景的回答。'

    conversation = _format_conversation_history(session_id)
    if conversation:
        prompt = f"""## 历史对话
{conversation}

## 当前问题
{user_message}"""
    else:
        prompt = user_message

    if rag_context:
        prompt = f"""{prompt}

{rag_context}

请结合上述知识库内容回答用户的问题。"""
    else:
        prompt = f"""{prompt}

（本次未检索到相关知识库文档，请基于自身知识回答）"""

    # 调用 LLM
    try:
        answer = _call_llm(prompt, system_prompt)
        # 保存到会话历史
        _add_to_history(session_id, 'user', user_message)
        _add_to_history(session_id, 'ai', answer)
        return {'ok': True, 'answer': answer, 'rag_used': rag_used, 'rag_disabled': False}
    except Exception as e:
        return {'ok': True, 'answer': f'❌ LLM 调用失败: {e}\n\n请检查 AI 后端服务是否正常运行。', 'rag_used': False, 'rag_disabled': False}


def parse_intent(user_message: str) -> dict:
    """解析用户意图，返回结构化信息"""
    system_prompt = """你是一个数据库巡检助手。用户会用自然语言描述巡检需求。
请从用户输入中提取以下字段，以 JSON 格式输出：
{
  "db_type": "mysql|mariadb|pg|postgresql|oracle|dm|sqlserver|tidb|kingbase|ivorysql|halodb|hgdb|highgo|yashandb|gbase|oceanbase|mongodb|db2|clickhouse|uxdb|unknown",
  "db_name": "数据源名称（如 MySQL-01，注意保留 HgDB/HGDB/瀚高 等原生大小写与品牌名）或空字符串",
  "scope": "connection_count|lock_wait|slow_queries|all",
  "need_report": true或false
}
只输出 JSON，不要输出其他内容。"""

    prompt = f'输入："{user_message}"'
    response = _call_llm(prompt, system_prompt)

    # 解析 JSON
    try:
        # 尝试提取 JSON
        import re
        match = re.search(r'\{[^{}]*\}', response, re.DOTALL)
        if match:
            data = json.loads(match.group())
        else:
            data = json.loads(response)

        # 标准化返回值
        db_type = data.get('db_type', 'unknown')
        if db_type == 'postgresql':
            db_type = 'pg'
        elif db_type == 'highgo':
            db_type = 'hgdb'
        elif db_type in ('kingbasees', 'kingbase_es'):
            db_type = 'kingbase'
        elif db_type == 'sqlserver':
            db_type = 'sqlserver'

        scope = data.get('scope', 'all')
        need_report = data.get('need_report', scope == 'all')

        return {
            'db_type': db_type,
            'db_name': data.get('db_name', ''),
            'scope': scope,
            'need_report': need_report,
            'raw': data,
        }
    except Exception:
        # 解析失败，返回默认值
        return {
            'db_type': 'unknown',
            'db_name': '',
            'scope': 'all',
            'need_report': True,
            'raw': {},
        }


def list_instances_by_type(db_type: str):
    """列出指定 db_type 的所有数据源（名称列表）。

    类型判定走 driver_registry.normalize_db_type：``_jdbc`` 等连接实现后缀不改变
    数据库种类（oracle_jdbc/oracle 视为同种），避免「按类型筛选却漏掉 JDBC 实例」。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.driver_registry import normalize_db_type
        im = get_instance_manager()
        instances = im.get_all_instances(mask_password=False)
        nt = normalize_db_type(db_type or '').lower()
        return [inst.get('name', '') for inst in instances
                if inst.get('db_type') and normalize_db_type(inst.get('db_type')).lower() == nt]
    except Exception:
        return []


def match_datasource(db_name: str, db_type: str = None):
    """从 Pro InstanceManager 按名称匹配数据源，返回解密后的连接信息。

    匹配策略（防多数据源串库，对应 issue #59）：
      1. 大小写不敏感「精确匹配」实例名 → 优先采用；
      2. 否则收集所有「名称包含查询串」的实例；若传入 db_type，先用归一化类型
         过滤（oracle_jdbc/oracle 视为同种），再判定候选唯一性；
      3. 唯一候选 → 采用；出现 0 个或多于 1 个（歧义）→ 返回 None，
         交由上游反问用户，绝不静默选错已保存的数据源。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.driver_registry import normalize_db_type
        im = get_instance_manager()
        instances = im.get_all_instances(mask_password=False)

        if not db_name:
            return None

        db_name_lower = db_name.lower()

        # 1) 精确匹配（大小写不敏感）优先
        for inst in instances:
            if inst.get('name', '').lower() == db_name_lower:
                inst_id = inst.get('id')
                if inst_id:
                    decrypted = im.get_instance_decrypted(inst_id)
                    if decrypted:
                        return decrypted
                return inst

        # 2) 模糊（子串）匹配：先收集全部候选，再按唯一性 / 类型判定
        candidates = [inst for inst in instances
                      if db_name_lower and db_name_lower in inst.get('name', '').lower()]
        if db_type:
            nt = normalize_db_type(db_type).lower()
            candidates = [c for c in candidates
                          if normalize_db_type(c.get('db_type', '')).lower() == nt]

        if len(candidates) == 1:
            inst_id = candidates[0].get('id')
            if inst_id:
                decrypted = im.get_instance_decrypted(inst_id)
                if decrypted:
                    return decrypted
            return candidates[0]

        # 0 个或多于 1 个 → 歧义，返回 None 让上游反问，不静默选错
        return None
    except Exception:
        return None


def _resolve_inspection_candidates(db_name: str, db_type: str):
    """根据 AI 解析出的意图收集巡检候选数据源（防多数据源串库，对应 issue #59）。

    返回候选实例摘要列表 ``[{'id','name','db_type','host','port'}, ...]``：

      * 给了 ``db_name``：按名称子串匹配得到「相似」候选；若同时给了 ``db_type``
        （非 ``unknown``），再按归一化类型收窄（oracle_jdbc/oracle 视为同种）；
      * 没给 ``db_name`` 但给了 ``db_type``：取该类型全部实例；
      * 两者都没给（模糊「巡检」）：返回全部已配置实例，让用户从全量里挑。

    调用方据此：唯一 → 直接巡检；多个 → 全部列出让用户确认（绝不静默选错）；
    空 → 提示无匹配。
    """
    try:
        from modules.pro import get_instance_manager
        from modules.driver_registry import normalize_db_type
        im = get_instance_manager()
        instances = im.get_all_instances(mask_password=False)
    except Exception:
        return []

    def _summary(inst):
        return {
            'id': inst.get('id'),
            'name': inst.get('name', ''),
            'db_type': inst.get('db_type', ''),
            'host': inst.get('host', ''),
            'port': inst.get('port', ''),
        }

    nt = normalize_db_type(db_type or '').lower() if db_type and db_type != 'unknown' else ''
    db_name_lower = (db_name or '').strip().lower()

    if db_name_lower:
        cands = [i for i in instances if db_name_lower in (i.get('name', '') or '').lower()]
        if nt:
            cands = [i for i in cands if normalize_db_type(i.get('db_type', '')).lower() == nt]
        return [_summary(i) for i in cands]
    elif nt:
        cands = [i for i in instances if normalize_db_type(i.get('db_type', '')).lower() == nt]
        return [_summary(i) for i in cands]
    else:
        return [_summary(i) for i in instances]


def execute_simple_query(db_info: dict, db_type: str, scope: str) -> str:
    """执行简单查询，返回格式化文本"""
    results = []

    try:
        if db_type == 'mysql':
            import pymysql
            conn = pymysql.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 3306)),
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                charset='utf8mb4',
                connect_timeout=10
            )
            cur = conn.cursor()

            if scope == 'connection_count':
                cur.execute("SHOW STATUS LIKE 'Threads_connected'")
                row = cur.fetchone()
                results.append(f'当前连接数: {row[1] if row else "未知"}')

                cur.execute("SHOW STATUS LIKE 'Max_used_connections'")
                row = cur.fetchone()
                results.append(f'历史最大连接数: {row[1] if row else "未知"}')

                cur.execute("SHOW VARIABLES LIKE 'max_connections'")
                row = cur.fetchone()
                results.append(f'最大连接数限制: {row[1] if row else "未知"}')

            elif scope == 'slow_queries':
                cur.execute("SHOW GLOBAL VARIABLES LIKE 'slow_query_log'")
                row = cur.fetchone()
                results.append(f'慢查询日志: {"开启" if row and row[1] == "ON" else "关闭"}')

                cur.execute("SHOW GLOBAL STATUS LIKE 'Slow_queries'")
                row = cur.fetchone()
                results.append(f'慢查询数量: {row[1] if row else "0"}')

                cur.execute("SHOW GLOBAL VARIABLES LIKE 'long_query_time'")
                row = cur.fetchone()
                results.append(f'慢查询阈值: {row[1] if row else "10"} 秒')

            elif scope == 'lock_wait':
                cur.execute("SHOW ENGINE INNODB STATUS")
                row = cur.fetchone()
                if row:
                    status = row[2] if len(row) > 2 else ''
                    # 提取锁等待信息
                    import re
                    lock_match = re.search(r'(\d+) lock struct.*?(\d+) row lock', status, re.I)
                    if lock_match:
                        results.append(f'InnoDB 锁结构数: {lock_match.group(1)}')
                        results.append(f'InnoDB 行锁数: {lock_match.group(2)}')
                    else:
                        results.append('未检测到锁等待')

            cur.close()
            conn.close()

        elif db_type in ('pg', 'ivorysql', 'halodb', 'kingbase'):
            import psycopg2
            conn = psycopg2.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 5432)),
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                database=db_info.get('database', 'postgres'),
                connect_timeout=10
            )
            cur = conn.cursor()

            if scope == 'connection_count':
                cur.execute("SELECT count(*) FROM pg_stat_activity WHERE state = 'active'")
                row = cur.fetchone()
                results.append(f'当前活跃连接数: {row[0] if row else 0}')

                cur.execute("SELECT setting FROM pg_settings WHERE name = 'max_connections'")
                row = cur.fetchone()
                results.append(f'最大连接数限制: {row[0] if row else "未知"}')

                cur.execute("SELECT count(*) FROM pg_stat_activity")
                row = cur.fetchone()
                results.append(f'总连接数: {row[0] if row else 0}')

            elif scope == 'slow_queries':
                cur.execute("SHOW log_min_duration_statement")
                row = cur.fetchone()
                results.append(f'慢查询阈值: {row[0] if row else "未设置"}')

            elif scope == 'lock_wait':
                cur.execute("""SELECT l.pid, l.mode, l.granted, a.datname, a.query
                                FROM pg_locks l
                                JOIN pg_stat_activity a ON l.pid = a.pid
                                WHERE NOT l.granted""")
                rows = cur.fetchall()
                if rows:
                    results.append(f'等待中的锁: {len(rows)} 个')
                    for row in rows[:5]:
                        results.append(f'  PID {row[0]}: {row[1]} - {row[3]}')
                else:
                    results.append('未检测到锁等待')

            cur.close()
            conn.close()

        elif db_type == 'oracle':
            try:
                import oracledb
                conn = oracledb.connect(
                    user=db_info.get('user', ''),
                    password=db_info.get('password', ''),
                    host=db_info.get('host', ''),
                    port=int(db_info.get('port', 1521)),
                    service_name=db_info.get('service_name') or db_info.get('sid', 'orcl')
                )
                cur = conn.cursor()

                if scope == 'connection_count':
                    cur.execute("SELECT count(*) FROM v$session WHERE status = 'ACTIVE'")
                    row = cur.fetchone()
                    results.append(f'当前活跃会话数: {row[0] if row else 0}')

                    cur.execute("SELECT value FROM v$parameter WHERE name = 'sessions'")
                    row = cur.fetchone()
                    results.append(f'最大会话数限制: {row[0] if row else "未知"}')

                elif scope == 'lock_wait':
                    cur.execute("""SELECT s.sid, s.serial#, l.type, l.lmode, l.request
                                    FROM v$session s, v$lock l
                                    WHERE s.sid = l.sid AND l.request > 0""")
                    rows = cur.fetchall()
                    if rows:
                        results.append(f'等待中的锁: {len(rows)} 个')
                        for row in rows[:5]:
                            results.append(f'  SID {row[0]}: {row[2]} (mode={row[3]})')
                    else:
                        results.append('未检测到锁等待')

                cur.close()
                conn.close()
            except Exception as e:
                results.append(f'Oracle 连接失败: {e}')

        elif db_type == 'dm':
            try:
                import dmPython
                conn = dmPython.connect(
                    user=db_info.get('user', ''),
                    password=db_info.get('password', ''),
                    server=db_info.get('host', ''),
                    port=int(db_info.get('port', 5236))
                )
                cur = conn.cursor()

                if scope == 'connection_count':
                    cur.execute("SELECT COUNT(*) FROM V$INSTANCE")
                    row = cur.fetchone()
                    results.append(f'达梦实例: {"正常" if row and row[0] > 0 else "异常"}')

                    cur.execute("SELECT COUNT(*) FROM V$SESSIONS")
                    row = cur.fetchone()
                    results.append(f'当前会话数: {row[0] if row else 0}')

                cur.close()
                conn.close()
            except Exception as e:
                results.append(f'达梦连接失败: {e}')

        elif db_type == 'sqlserver':
            try:
                import pyodbc
                conn_str = _build_sqlserver_conn_str(
                    db_info.get('host'), db_info.get('port', 1433),
                    db_info.get('user', ''), db_info.get('password', ''), timeout=10
                )
                conn = pyodbc.connect(conn_str, timeout=10)
                cur = conn.cursor()

                if scope == 'connection_count':
                    cur.execute("SELECT count(*) FROM sys.dm_exec_sessions WHERE is_user_process = 1")
                    row = cur.fetchone()
                    results.append(f'当前用户会话数: {row[0] if row else 0}')

                    cur.execute("SELECT value FROM sys.configurations WHERE name = 'user connections'")
                    row = cur.fetchone()
                    results.append(f'最大连接数配置: {row[0] if row else "动态"}')

                elif scope == 'lock_wait':
                    cur.execute("""SELECT r.session_id, r.blocking_session_id, t.text
                                    FROM sys.dm_exec_requests r
                                    CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) t
                                    WHERE r.blocking_session_id > 0""")
                    rows = cur.fetchall()
                    if rows:
                        results.append(f'阻塞会话: {len(rows)} 个')
                        for row in rows[:5]:
                            results.append(f'  Session {row[0]} 被 {row[1]} 阻塞')
                    else:
                        results.append('未检测到阻塞')

                cur.close()
                conn.close()
            except Exception as e:
                results.append(f'SQL Server 连接失败: {e}')

        elif db_type == 'tidb':
            import pymysql
            conn = pymysql.connect(
                host=db_info.get('host', ''),
                port=int(db_info.get('port', 4000)),
                user=db_info.get('user', ''),
                password=db_info.get('password', ''),
                charset='utf8mb4',
                connect_timeout=10
            )
            cur = conn.cursor()

            if scope == 'connection_count':
                cur.execute("SHOW STATUS LIKE 'Threads_connected'")
                row = cur.fetchone()
                results.append(f'当前连接数: {row[1] if row else "未知"}')

            cur.close()
            conn.close()

    except Exception as e:
        results.append(f'查询执行失败: {e}')

    if not results:
        return '未获取到数据'

    return '\n'.join(results)


def _start_chat_inspection_task(task_id, db_type, db_info, inspector_name,
                                template_id=None, chapter_ids=None):
    """聊天巡检统一的任务分发（与 api_start_inspection 对齐）。

    关键修复（聊天两条路径此前都缺失）：
    1. 必须写入 db_info['_db_type']，否则 run_inspection_task 取到 None 会直接
       emit error 后 return，而 tasks[task_id]['status'] 永远停留在 'running'，
       前端 pollChatTaskStatus 无限「正在巡检」。
    2. JVM 类数据库（HGDB/DB2/SQLServer-JDBC/Oracle-JDBC 等）必须隔离到子进程，
       否则进程内 JVM 会钉死 gevent hub（界面/控制台无输出、卡死）。正式巡检入口
       已统一走 _run_inspection_subprocess，聊天路径此前没接，HGDB 必然走到死锁分支。
    3. 分发异常兜底：失败时把 status 置 error 并写 error_msg，保证轮询端能看到失败。
    """
    db_info['_db_type'] = db_type
    try:
        if db_type in JVM_INSPECTION_DB_TYPES:
            t = threading.Thread(
                target=_run_inspection_subprocess,
                args=(task_id, db_type, db_info, inspector_name, template_id, chapter_ids))
        else:
            t = threading.Thread(
                target=run_inspection_task,
                args=(task_id, db_info, inspector_name, template_id, chapter_ids))
        t.daemon = True
        t.start()
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        _task = tasks.get(task_id)
        if _task is not None:
            _task['status'] = 'error'
            _task['error_msg'] = '巡检任务启动失败: %s' % e


# 平台数据查询：数据源类型别名 → 实例存储的 db_type 集合（确定性匹配，不依赖 LLM）。
# ASCII 别名用词边界正则匹配（避免 'dm' 误伤 'admin' 等），中文别名直接子串匹配。
_PLATFORM_TYPE_ALIASES = [
    # (显示名, [中文别名], [ASCII 别名], [db_type 集合])
    ('达梦', ('达梦',), ('dm',), ('dm',)),
    ('MySQL', (), ('mysql',), ('mysql',)),
    ('MariaDB', (), ('mariadb',), ('mariadb',)),
    ('PostgreSQL', ('pgsql',), ('postgresql', 'postgres', 'pgsql', 'pg'), ('pg',)),
    ('Oracle', ('甲骨文',), ('oracle',), ('oracle', 'oracle_jdbc')),
    ('SQL Server', (), ('sqlserver', 'sql server', 'mssql'), ('sqlserver', 'sqlserver_jdbc')),
    ('MongoDB', ('芒果库',), ('mongodb', 'mongo'), ('mongodb',)),
    ('Redis', (), ('redis',), ('redis',)),
    ('HGDB', ('瀚高', '瀚高库'), ('hgdb', 'highgo'), ('hgdb',)),
    ('Kingbase', ('人大金仓', '金仓'), ('kingbase', 'kingbasees'), ('kingbase',)),
    ('IvorySQL', (), ('ivorysql',), ('ivorysql',)),
    ('HaloDB', ('羲和', 'halo'), ('halodb',), ('halodb',)),
    ('UXDB', (), ('uxdb',), ('uxdb',)),
    ('GBase', ('南大通用',), ('gbase',), ('gbase',)),
    ('DB2', (), ('db2',), ('db2',)),
    ('ClickHouse', (), ('clickhouse',), ('clickhouse',)),
    ('TiDB', (), ('tidb',), ('tidb',)),
    ('OceanBase', (), ('oceanbase',), ('oceanbase',)),
    ('YashanDB', ('崖山',), ('yashandb',), ('yashandb',)),
]

_ASCII_TYPE_PATTERNS = [
    (label, canonical, re.compile(r'(?<![a-z0-9])' + re.escape(a) + r'(?![a-z0-9])'))
    for label, _zh, ascii_aliases, types in _PLATFORM_TYPE_ALIASES
    for a in ascii_aliases
    for canonical in (tuple(t for t in types),)
]


def _detect_platform_type_filter(msg):
    """从消息中确定性识别数据源类型词。返回 (显示名 or None, db_type 集合 or None)。

    中文别名子串匹配 + ASCII 别名词边界匹配，两轮任一命中即返回；
    未命中返回 (None, None)，调用方保持全量清单行为不变。
    """
    for label, zh_aliases, _a, types in _PLATFORM_TYPE_ALIASES:
        for zh in zh_aliases:
            if zh in msg:
                return label, set(types)
    for label, _t, pat in _ASCII_TYPE_PATTERNS:
        if pat.search(msg):
            # 回查显示名对应的完整 db_type 集合（同 label 可能多个 db_type 变体）
            types = set()
            for l2, _z, _a2, t2 in _PLATFORM_TYPE_ALIASES:
                if l2 == label:
                    types |= set(t2)
            return label, types
    return None, None


def _try_platform_query(message):
    """平台数据查询意图：用户想查询平台自身的数据（数据源/实例列表等）。

    命中规则：同时包含「目标词（数据源/实例/连接/数据库等）」与「列举词（列出/查看/有哪些/所有/全部等）」。
    命中后直接读取 InstanceManager，返回真实清单，而不是交给 LLM 凭训练知识瞎编（答非所问）。
    若消息中还带有明确的数据库类型词（达梦/MySQL/HGDB…），只返回该类型的数据源
    （如「列一下达梦数据源」→ 仅 DM 实例），不满足时提示现有类型分布。

    未命中返回 None，caller 继续走 inspect/qa 分类。
    """
    msg = (message or '').strip().lower()
    if not msg:
        return None

    type_label, type_filter = _detect_platform_type_filter(msg)

    has_target = any(k in msg for k in ('数据源', '实例', 'database', '连接',
                                        '数据库实例', 'datasource', 'instance', '连接配置'))
    has_listing = any(k in msg for k in ('列出', '列一下', '列出所有', '查看', '显示',
                                         '有哪些', '所有', '全部', '列举', '看看', 'list', 'show',
                                         '一共有', '有几个', '数量'))
    # 提到具体类型 + 列举词也算查询意图（如「列一下达梦」「有哪些 mysql」）
    if type_filter:
        has_target = True
    if not (has_target and has_listing):
        return None

    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        instances = im.get_all_instances(mask_password=True)
    except Exception as e:
        return '⚠️ 获取数据源列表失败：%s' % e

    if type_filter:
        instances = [i for i in instances if (i.get('db_type') or '').lower() in type_filter]
        if not instances:
            # 按类型统计现有分布，帮用户确认平台里到底有什么
            dist = {}
            for i in im.get_all_instances(mask_password=True):
                dist[i.get('db_type', '-')] = dist.get(i.get('db_type', '-'), 0) + 1
            dist_txt = '、'.join('%s(%d)' % (k, v) for k, v in sorted(dist.items()))
            return ('平台当前没有 **%s** 类型的数据源。\n\n当前已配置的数据源类型：%s。'
                    '如需添加，请到「数据源管理」新增。' % (type_label, dist_txt or '无'))

    if not instances:
        return '当前平台没有任何已配置的数据源。请先在「数据源管理」中添加数据库实例。'

    head = ('平台当前共有 **%d** 个 **%s** 数据源：' % (len(instances), type_label)
            if type_filter else '平台当前共有 **%d** 个已配置的数据源：' % len(instances))
    lines = [head, '',
             '| # | 名称 | 类型 | 地址 |', '| --- | --- | --- | --- |']
    for i, inst in enumerate(instances, 1):
        name = inst.get('name', '-')
        db_type = inst.get('db_type', '-')
        host = inst.get('host', '-')
        port = inst.get('port', '-')
        lines.append('| %d | %s | %s | %s:%s |' % (i, name, db_type, host, port))
    return '\n'.join(lines)


# ───────────────────────────────────────────────────────────
# 智能诊断 / 工作流 意图助手（让 AI 聊天助手贯通诊断中心与工作流）
# ───────────────────────────────────────────────────────────
def _list_instance_names():
    """返回平台所有已配置数据源名称列表。"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        return [i.get('name', '') for i in im.get_all_instances(mask_password=True) if i.get('name')]
    except Exception:
        return []


def _match_chat_instance(message, chat_context=None):
    """从聊天消息（或上下文）提取并匹配平台数据源，返回解密后的实例 dict（含 id）；无则返回 None。

    多数据源场景防串库（issue #59）：名称解析出现歧义时返回 None，交由上游反问，
    绝不静默连接错误的已保存数据源。
    """
    intent = parse_intent(message) if isinstance(message, str) else {}
    db_type = intent.get('db_type')
    name = (intent.get('db_name') or '').strip()
    if not name and chat_context:
        name = (chat_context.get('datasource_name') or '').strip()
    if not name:
        low = message.lower()
        # 消息里同时命中多个实例名 → 歧义，不臆测，交由上游反问
        hits = [cand for cand in _list_instance_names() if cand and cand.lower() in low]
        name = hits[0] if len(hits) == 1 else ''
    if not name:
        return None
    return match_datasource(name, db_type=db_type)


def _match_chat_workflow(message):
    """从消息匹配工作流；返回 (wf_id, wf_name) 或 None。"""
    try:
        from modules.intelligence.workflow_store import list_workflows
        wfs = list_workflows()
    except Exception:
        return None
    if not wfs:
        return None
    low = message.lower()
    # 精确名匹配
    for wf in wfs:
        n = (wf.get('name') or '').strip()
        if n and n.lower() == low:
            return wf.get('id'), n
    # 子串匹配
    for wf in wfs:
        n = (wf.get('name') or '').strip()
        if n and n.lower() in low:
            return wf.get('id'), n
    return None


def _run_workflow_by_id(wf_id, instance_id, goal):
    """复用工作流引擎执行已保存工作流（与 /api/intelligence/workflows/<id>/run 同源逻辑）。"""
    from modules.intelligence.workflow_store import get_workflow
    from modules.intelligence.workflow import Workflow, Step
    wf = get_workflow(int(wf_id))
    if not wf:
        raise ValueError('workflow not found')
    steps = [
        Step(id=str(s.get('id')), kind=s.get('kind', 'specialist'),
             ref=s.get('ref', '') or '', args=s.get('args') or {},
             label=s.get('label') or str(s.get('id')))
        for s in wf.get('steps', [])
    ]
    edges = [(str(e[0]), str(e[1])) for e in wf.get('edges', [])
             if isinstance(e, (list, tuple)) and len(e) == 2]
    engine = Workflow(steps, edges)
    return engine.run(goal=goal, instance_id=str(instance_id), inputs={})


def _format_diagnose_result(result):
    """把 DiagnosticHub._finalize 的结果 dict 格式化为可读 Markdown 摘要。"""
    if not isinstance(result, dict):
        return '```\n%s\n```' % str(result)
    goal = result.get('goal') or ''
    meta = result.get('target_meta') or {}
    if not isinstance(meta, dict):
        meta = {}
    db_type = meta.get('db_type') or result.get('target') or ''
    host = meta.get('host') or ''
    seq = result.get('sequence') or []
    specialists = result.get('specialists') or {}
    findings = result.get('findings') or []
    plan = result.get('plan') or {}
    notes = result.get('notes') or []
    review = result.get('review') or {}
    iteration = result.get('iteration')

    lines = ['## 🔍 智能诊断结果']
    if goal:
        lines.append('**目标**：%s' % goal)
    if db_type or host:
        lines.append('**对象**：%s @ %s' % (db_type, host))
    if iteration:
        lines.append('**迭代轮次**：%s' % iteration)
    if seq:
        names = [specialists.get(s, s) for s in seq]
        lines.append('**协同专家**：' + '、'.join(str(n) for n in names))
    focus = result.get('focus')
    if isinstance(focus, dict) and focus:
        side_n = focus.get('side_count') or 0
        lines.append('**模式**：定向分析（%s），只回答所问%s' % (
            focus.get('topic_label') or '定向',
            ('，另有 %d 条与该问题无关的发现未展示' % side_n) if side_n else ''))
    if findings:
        lines.append('')
        lines.append('### 发现（%d）' % len(findings))
        for i, f in enumerate(findings, 1):
            if not isinstance(f, dict):
                continue
            title = f.get('title') or f.get('name') or ('发现 %d' % i)
            sev = f.get('severity') or f.get('level') or ''
            summary = f.get('summary') or f.get('detail') or ''
            rec = f.get('recommendation') or f.get('suggestion') or f.get('action') or ''
            lines.append('%d. **[%s] %s**' % (i, sev, title))
            if summary:
                lines.append('   - %s' % summary)
            if rec:
                lines.append('   - 建议：%s' % rec)
    if isinstance(plan, dict):
        steps = plan.get('steps') or plan.get('recommendations') or []
        if steps:
            lines.append('')
            lines.append('### 处置方案')
            for s in steps:
                if isinstance(s, dict):
                    lines.append('- %s' % (s.get('title') or s.get('text')
                                          or s.get('content') or s))
                else:
                    lines.append('- %s' % s)
    if isinstance(review, dict) and review:
        lines.append('')
        lines.append('### Reviewer 把关')
        lines.append('- 结论：%s（置信度 %s）' % (review.get('approved'), review.get('confidence')))
        if review.get('summary'):
            lines.append('- %s' % review.get('summary'))
    if notes:
        lines.append('')
        lines.append('### 备注')
        for n in notes[:12]:
            lines.append('- %s' % n)
    return '\n'.join(lines)


def _format_workflow_result(result, wf_name):
    """把 Workflow.run 的结果 dict 格式化为可读 Markdown 摘要。"""
    if not isinstance(result, dict):
        return '```\n%s\n```' % str(result)
    executed = result.get('steps_executed') or []
    log = result.get('log') or []
    cancelled = result.get('cancelled')
    outputs = result.get('outputs') or {}
    lines = ['## ⚙️ 工作流执行结果', '**工作流**：%s' % wf_name,
             '**已执行节点**：%d 个' % len(executed)]
    if log:
        lines.append('')
        lines.append('| 节点 | 状态 | 说明 |')
        lines.append('| --- | --- | --- |')
        for e in log:
            if not isinstance(e, dict):
                continue
            sid = e.get('step', '')
            status = e.get('status', '')
            reason = e.get('reason') or e.get('error') or ''
            lines.append('| %s | %s | %s |' % (sid, status, reason))
    if cancelled:
        lines.append('⚠️ 工作流被中途取消。')
    if outputs:
        lines.append('')
        lines.append('### 节点产出')
        for k, v in outputs.items():
            val = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            if len(val) > 600:
                val = val[:600] + '…'
            lines.append('- **%s**: %s' % (k, val))
    return '\n'.join(lines)


def _stream_diagnose_response(message, chat_context):
    """SSE：对指定数据源启动智能诊断（多专家协同），逐事件回灌聊天框。"""
    inst = _match_chat_instance(message, chat_context)
    if not inst:
        names = _list_instance_names()
        if names:
            tip = ('⚠️ 未识别到要诊断的数据源。可用的有：' + '、'.join(names)
                   + '。\n请指明，例如「诊断一下 MySQL-01」。')
        else:
            tip = '⚠️ 当前平台还没有已配置的数据源，请先在「数据源管理」添加实例。'
        yield f"data: {json.dumps({'type': 'chunk', 'content': tip}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return
    instance_id = inst.get('id') or inst.get('name')
    name = inst.get('name', '')
    yield f"data: {json.dumps({'type': 'chunk', 'content': '🧭 已对 **%s** 启动智能诊断（多专家协同）...' % name}, ensure_ascii=False)}\n\n"
    try:
        from modules.intelligence.hub import get_hub
        hub = get_hub()
        for evt in hub.dispatch_stream(goal=message or '对目标数据源做一次协同诊断',
                                       instance_id=str(instance_id)):
            et = evt.get('type')
            if et == 'coordinator':
                seq = evt.get('sequence') or []
                yield f"data: {json.dumps({'type': 'chunk', 'content': '📋 诊断规划：将依次协同 %d 个专家。' % len(seq)}, ensure_ascii=False)}\n\n"
            elif et == 'progress' and evt.get('phase') == 'start':
                yield f"data: {json.dumps({'type': 'chunk', 'content': '🔍 专家 **%s** 执行中（%d/%d，第 %d 轮）...' % (evt.get('name', evt.get('current')), evt.get('index', 0), evt.get('total', 0), evt.get('iteration', 1))}, ensure_ascii=False)}\n\n"
            elif et == 'replan':
                yield f"data: {json.dumps({'type': 'chunk', 'content': '🔄 基于本轮新发现重规划，追加专项专家...'}, ensure_ascii=False)}\n\n"
            elif et == 'review':
                rv = evt.get('result') or {}
                yield f"data: {json.dumps({'type': 'chunk', 'content': '✅ Reviewer 把关：approved=%s，置信度 %s' % (rv.get('approved'), rv.get('confidence'))}, ensure_ascii=False)}\n\n"
            elif et == 'result':
                summary = _format_diagnose_result(evt.get('result'))
                yield f"data: {json.dumps({'type': 'chunk', 'content': summary}, ensure_ascii=False)}\n\n"
            elif et == 'error':
                yield f"data: {json.dumps({'type': 'chunk', 'content': '⚠️ 诊断出错：%s' % evt.get('msg')}, ensure_ascii=False)}\n\n"
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        yield f"data: {json.dumps({'type': 'chunk', 'content': '⚠️ 智能诊断失败：%s' % e}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'done'})}\n\n"


def _stream_workflow_response(message, chat_context):
    """SSE：解析工作流 + 实例并启动执行，回灌进度与结果。"""
    wf = _match_chat_workflow(message)
    if not wf:
        try:
            from modules.intelligence.workflow_store import list_workflows
            wfs = list_workflows()
        except Exception:
            wfs = []
        if wfs:
            names = '、'.join(w.get('name', '') for w in wfs if w.get('name'))
            tip = ('⚠️ 未识别到要启动的工作流。可用的有：' + names
                   + '。\n请指明，例如「启动工作流 每日巡检编排」。')
        else:
            tip = '⚠️ 当前还没有已保存的工作流，请先在「智能诊断中心 → 工作流编排」创建。'
        yield f"data: {json.dumps({'type': 'chunk', 'content': tip}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return
    wf_id, wf_name = wf
    inst = _match_chat_instance(message, chat_context)
    if not inst:
        names = _list_instance_names()
        if names:
            tip = ('⚠️ 启动工作流需要指定目标数据源。可用的有：' + '、'.join(names)
                   + '。\n例如「在 MySQL-01 上启动工作流 %s」。' % wf_name)
        else:
            tip = '⚠️ 当前平台还没有已配置的数据源，无法启动工作流。'
        yield f"data: {json.dumps({'type': 'chunk', 'content': tip}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return
    instance_id = inst.get('id') or inst.get('name')
    yield f"data: {json.dumps({'type': 'chunk', 'content': '⚙️ 已启动工作流 **%s**（目标 **%s**）...' % (wf_name, inst.get('name', ''))}, ensure_ascii=False)}\n\n"
    try:
        result = _run_workflow_by_id(wf_id, instance_id, message or '执行工作流')
        summary = _format_workflow_result(result, wf_name)
        yield f"data: {json.dumps({'type': 'chunk', 'content': summary}, ensure_ascii=False)}\n\n"
    except Exception as e:
        import traceback, sys
        traceback.print_exc(file=sys.stdout)
        yield f"data: {json.dumps({'type': 'chunk', 'content': '⚠️ 工作流启动/执行失败：%s' % e}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'done'})}\n\n"


def _handle_diagnose_nonstream(message, chat_context):
    """非流式（/api/chat fallback）：执行智能诊断并返回结果。"""
    inst = _match_chat_instance(message, chat_context)
    if not inst:
        names = _list_instance_names()
        if names:
            return jsonify({'ok': True, 'type': 'qa',
                            'message': '⚠️ 未识别到要诊断的数据源。可用的有：' + '、'.join(names)
                                       + '。\n请指明，例如「诊断一下 MySQL-01」。'})
        return jsonify({'ok': True, 'type': 'qa',
                        'message': '⚠️ 当前平台还没有已配置的数据源，请先在「数据源管理」添加实例。'})
    instance_id = inst.get('id') or inst.get('name')
    try:
        from modules.intelligence.hub import get_hub
        hub = get_hub()
        result = hub.dispatch(goal=message or '对目标数据源做一次协同诊断',
                              instance_id=str(instance_id))
        summary = _format_diagnose_result(result)
    except Exception as e:
        return jsonify({'ok': True, 'type': 'qa', 'message': '⚠️ 智能诊断失败：%s' % e})
    return jsonify({'ok': True, 'type': 'qa', 'message': summary, 'intelligence_diagnose': True})


def _handle_workflow_nonstream(message, chat_context):
    """非流式（/api/chat fallback）：启动工作流并返回结果。"""
    wf = _match_chat_workflow(message)
    if not wf:
        try:
            from modules.intelligence.workflow_store import list_workflows
            wfs = list_workflows()
        except Exception:
            wfs = []
        if wfs:
            names = '、'.join(w.get('name', '') for w in wfs if w.get('name'))
            return jsonify({'ok': True, 'type': 'qa',
                            'message': '⚠️ 未识别到要启动的工作流。可用的有：' + names + '。'})
        return jsonify({'ok': True, 'type': 'qa',
                        'message': '⚠️ 当前还没有已保存的工作流，请先在「智能诊断中心 → 工作流编排」创建。'})
    wf_id, wf_name = wf
    inst = _match_chat_instance(message, chat_context)
    if not inst:
        names = _list_instance_names()
        if names:
            return jsonify({'ok': True, 'type': 'qa',
                            'message': '⚠️ 启动工作流需要指定目标数据源。可用的有：' + '、'.join(names) + '。'})
        return jsonify({'ok': True, 'type': 'qa',
                        'message': '⚠️ 当前平台还没有已配置的数据源，无法启动工作流。'})
    instance_id = inst.get('id') or inst.get('name')
    try:
        result = _run_workflow_by_id(wf_id, instance_id, message or '执行工作流')
        summary = _format_workflow_result(result, wf_name)
    except Exception as e:
        return jsonify({'ok': True, 'type': 'qa', 'message': '⚠️ 工作流启动/执行失败：%s' % e})
    return jsonify({'ok': True, 'type': 'qa', 'message': summary, 'intelligence_workflow': True})


def _stream_inspection_response(data, message, session_id, chat_context):
    """巡检意图：解析→匹配数据源→执行巡检，通过SSE返回结果"""
    import time

    # 1. 解析意图
    intent = parse_intent(message)
    db_type = intent.get('db_type', 'unknown')
    db_name = intent.get('db_name', '')
    scope = intent.get('scope', 'all')
    need_report = intent.get('need_report', scope == 'all')

    print(f'[AI Stream] 巡检意图: db_type={db_type}, db_name={db_name}, scope={scope}', flush=True)

    # 2. 解析候选数据源并确认（AI 助手巡检：先列出候选让用户确认，防多数据源串库）
    ds = None
    matched_name = None

    # 2.0 候选按钮点选回传：显式 instance_id 优先，直接取实例，跳过名称模糊解析
    # （防止 LLM 对「巡检 <名称>」解析漂移导致再次列出全部候选）
    explicit_id = str(data.get('instance_id') or '').strip()
    if explicit_id:
        try:
            from modules.pro import get_instance_manager as _gim
            inst = _gim().get_instance_decrypted(explicit_id)
        except Exception:
            inst = None
        if inst:
            ds = inst
            matched_name = ds.get('name') or ''
            db_type = ds.get('db_type') or db_type

    if not ds:
        # 2.1 意图解析兜底：候选按钮回传的 db_name 优先于 LLM 解析结果
        if not db_name:
            db_name = str(data.get('db_name') or '').strip()
        candidates = _resolve_inspection_candidates(db_name, db_type)

        if len(candidates) == 1:
            try:
                from modules.pro import get_instance_manager
                _im = get_instance_manager()
                inst = _im.get_instance_decrypted(candidates[0]['id']) or candidates[0]
            except Exception:
                inst = candidates[0]
            if inst:
                ds = inst
                matched_name = ds.get('name') or db_name
                # 以匹配到的实例真实类型为准，避免 LLM 误判类型导致逻辑错配/串库
                db_type = ds.get('db_type') or db_type
        elif len(candidates) > 1:
            # 多个候选：全部列出让用户确认，绝不静默选错（candidates 带 id，点选回传直接命中）
            detail = '；'.join('%s（%s %s:%s）' % (c['name'], c['db_type'], c['host'], c['port'])
                               for c in candidates)
            yield (u"data: " + json.dumps({
                'type': 'inspect_ask',
                'message': u'🔍 匹配到 %d 个候选数据源，请确认要巡检哪一个：%s' % (len(candidates), detail),
                'candidates': candidates,
            }, ensure_ascii=False) + u"\n\n")
            return

    if not ds:
        # 无候选：尝试从请求体获取手动连接参数
        ds = {
            'host': data.get('host', ''),
            'port': data.get('port', 3306),
            'user': data.get('user', ''),
            'password': data.get('password', ''),
            'database': data.get('database', ''),
            'service_name': data.get('service_name', ''),
            'sid': data.get('sid', ''),
        }

    if not ds or not ds.get('host'):
        # 仍未确定：列出全部已配置数据源供用户选择
        all_insts = _resolve_inspection_candidates('', 'unknown')
        if all_insts:
            yield (u"data: " + json.dumps({
                'type': 'inspect_ask',
                'message': u'⚠️ 未匹配到巡检目标。已配置的数据源有：' + '、'.join(i['name'] for i in all_insts) + '。请指定要巡检的数据源名称。',
                'candidates': all_insts,
            }, ensure_ascii=False) + u"\n\n")
            return
        _warn = {
            'type': 'error',
            'message': '[WARN] 无法确定巡检目标。请指定数据源名称（如"巡检 MySQL-01"）或在上下文中选择数据源。',
        }
        yield f"data: {json.dumps(_warn, ensure_ascii=False)}\n\n"
        return

    # 3. 执行简单查询或启动巡检任务
    if scope in ('connection_count', 'lock_wait', 'slow_queries') and not need_report:
        try:
            result = execute_simple_query(ds, db_type, scope)
            yield f"data: {json.dumps({'type': 'inspect_result', 'message': result, 'scope': scope, 'db_name': matched_name or ds.get('name', '')}, ensure_ascii=False)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': f'[WARN] 执行查询失败: {e}'}, ensure_ascii=False)}\n\n"
        return

    # 全库巡检：启动任务
    task_id = str(uuid.uuid4())
    db_info = {
        'ip': ds.get('host', ''),
        'port': int(ds.get('port', 3306)),
        'user': ds.get('user', ''),
        'password': ds.get('password', ''),
        'database': ds.get('database') or ('highgo' if db_type == 'hgdb' else ('ivorysql' if db_type == 'ivorysql' else ('postgres' if db_type == 'pg' else ('DAMENG' if db_type == 'dm' else '')))),
        'service_name': ds.get('service_name') or ds.get('sid'),
        'name': ds.get('name', db_name or ds.get('host', '')),
    }
    # SQL Server (JDBC) 双轨驱动参数透传
    if db_type == 'sqlserver_jdbc':
        # 旧实例缺失该字段时缺省走 jdbc（显式配置的 odbc/auto 仍保留）
        db_info['connection_mode'] = ds.get('connection_mode') or 'jdbc'
        db_info['jdbc_url'] = ds.get('jdbc_url') or ''
        db_info['encrypt'] = bool(ds.get('encrypt', False))
        db_info['trust_server_certificate'] = bool(ds.get('trust_server_certificate', True))
    # SSH 字段从数据源实例透传（含 ssh_tunnel 隧道开关，issue #64）。
    # 否则开启隧道开关后智能诊断中心巡检仍直连数据库（不建隧道）。
    if ds.get('ssh_host'):
        db_info.update({
            'ssh_host':         ds.get('ssh_host', ''),
            'ssh_port':         int(ds.get('ssh_port', 22)),
            'ssh_user':         ds.get('ssh_user', 'root'),
            'ssh_password':     ds.get('ssh_password', ''),
            'ssh_key_file':     ds.get('ssh_key_file', ''),
            'ssh_key_password': ds.get('ssh_key_password', ''),
            'ssh_ebpf':         ds.get('ssh_ebpf', True),
            'ssh_tunnel':       bool(ds.get('ssh_tunnel', False)),
        })

    inspector_name = data.get('inspector_name', 'Jack')
    tasks[task_id] = {
        'id': task_id,
        'db_type': db_type,
        'db_info': db_info,
        'inspector': inspector_name,
        'status': 'running',
        'started_at': datetime.datetime.now().isoformat(),
    }

    # 统一分发：补 _db_type + JVM 类型走子进程，避免「正在巡检」永远不结束
    _start_chat_inspection_task(task_id, db_type, db_info, inspector_name)

    # 通过 SSE 告诉前端巡检已启动
    yield f"data: {json.dumps({'type': 'inspect_start', 'task_id': task_id, 'message': f'🔍 已启动 **{matched_name or db_name or db_type}** 的巡检任务...', 'db_name': matched_name or ds.get('name', ''), 'host': ds.get('host', ''), 'port': ds.get('port', ''), 'db_type': db_type}, ensure_ascii=False)}\n\n"


@app.route('/api/chat/stream', methods=['POST'])
def api_chat_stream():
    """SSE 流式返回 AI 回复（v2.6.3+）自动意图分类"""
    try:
        data = request.get_json() or {}
        message = data.get('message', '')
        session_id = data.get('session_id', 'default')

        # 提取上下文
        chat_context = {
            'page': data.get('page', 'unknown'),
            'page_title': data.get('page_title', ''),
            'datasource_id': data.get('datasource_id', ''),
            'datasource_name': data.get('datasource_name', ''),
            'db_type': data.get('db_type', ''),
            'sql_content': data.get('sql_content', ''),
            'template_id': data.get('template_id', None),
        }

        if not message:
            return jsonify({'error': '消息不能为空'}), 400

        # ═══ 平台数据查询意图（优先于问答/巡检分类）═══
        # 例如「列一下所有数据源」应直接查平台返回清单，而非交给 LLM 泛答。
        platform_reply = _try_platform_query(message)
        if platform_reply is not None:
            def _gen_pq():
                yield f"data: {json.dumps({'type': 'qa', 'message': platform_reply}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return Response(_gen_pq(), mimetype='text/event-stream')

        # ═══ 意图分类（自动判断问答 vs 巡检）═══
        chat_intent = _classify_chat_intent(message)
        print(f'[AI Stream] 意图分类: "{message[:40]}" → {chat_intent}', flush=True)

        # ═══ 智能诊断意图：贯通诊断中心（多专家协同）═══
        if chat_intent == 'diagnose':
            return Response(
                _stream_diagnose_response(message, chat_context),
                mimetype='text/event-stream'
            )

        # ═══ 启动工作流意图：贯通工作流编排 ═══
        if chat_intent == 'workflow':
            return Response(
                _stream_workflow_response(message, chat_context),
                mimetype='text/event-stream'
            )

        # ═══ 巡检模式：直接执行巡检 ═══
        if chat_intent == 'inspect':
            return Response(
                _stream_inspection_response(data, message, session_id, chat_context),
                mimetype='text/event-stream'
            )

        # ═══ 问答模式：流式 LLM 回复（原有逻辑）═══
        cfg = _load_ai_config()
        backend = cfg.get('backend', 'ollama')
        rag_cfg = cfg.get('rag', {})
        rag_enabled = rag_cfg.get('enabled', True) if isinstance(rag_cfg, dict) else True

        # 检查 AI 后端是否可用
        ai_available = backend in ('ollama', 'openai')
        if backend == 'openai' and not cfg.get('online_enabled', False):
            ai_available = False

        if not ai_available:
            def gen_error():
                yield f"data: {json.dumps({'type': 'error', 'message': 'AI 后端未启用'}, ensure_ascii=False)}\n\n"
            return Response(gen_error(), mimetype='text/event-stream')

        system_prompt = """你是 DBCheck 数据库运维智能助手，专门帮助用户解答数据库运维、性能优化、故障排查等方面的问题。

回答规则：
1. 如果知识库中有相关文档，优先参考知识库内容回答
2. 如果没有知识库参考，基于自身知识回答
3. 回答要简洁实用，多给具体建议和命令示例
4. 涉及 SQL 时注明适用的数据库类型
5. 使用 Markdown 格式排版（支持代码块、表格、加粗等）
6. 如果问题与数据库运维无关，礼貌地说明能力范围"""
        
        # 注入上下文
        if chat_context.get('page'):
            ctx_parts = []
            page_title = chat_context.get('page_title', '')
            if page_title:
                ctx_parts.append(f'当前页面：{page_title}')
            else:
                ctx_parts.append(f'当前页面：{chat_context["page"]}')
            ds_name = chat_context.get('datasource_name', '')
            if ds_name:
                ctx_parts.append(f'当前数据源：{ds_name}')
            db_type = chat_context.get('db_type', '')
            if db_type:
                ctx_parts.append(f'数据库类型：{db_type}')
            sql_content = chat_context.get('sql_content', '')
            if sql_content and len(sql_content.strip()) > 0:
                sql_preview = sql_content[:500] + ('...' if len(sql_content) > 500 else '')
                ctx_parts.append(f'当前 SQL 编辑器内容：\n```sql\n{sql_preview}\n```')
            template_id = chat_context.get('template_id', None)
            if template_id:
                ctx_parts.append(f'当前巡检模板 ID：{template_id}')
            
            if ctx_parts:
                system_prompt += '\n\n## 当前上下文（用户当前正在操作的界面信息）\n' + '\n'.join(ctx_parts) + \
                    '\n请根据上下文，给出更贴合用户当前场景的回答。'
        
        # 构建完整 prompt
        conversation = _format_conversation_history(session_id)
        if conversation:
            prompt = f"## 历史对话\n{conversation}\n\n## 当前问题\n{message}"
        else:
            prompt = message
        
        # RAG 检索
        rag_context = ''
        try:
            from modules.rag import RAGRetriever, VectorStore, OllamaEmbedding, OpenAIEmbedding
            vs = VectorStore()
            stats = vs.get_collection_stats()
            if stats.get('total_chunks', 0) > 0 and rag_enabled:
                if backend == 'ollama':
                    emb = OllamaEmbedding()
                else:
                    emb = OpenAIEmbedding(
                        api_url=cfg.get('online_api_url', 'https://api.openai.com/v1'),
                        model=cfg.get('online_model', 'text-embedding-3-small'),
                        api_key=cfg.get('api_key', ''),
                    )
                retriever = RAGRetriever(vs, emb)
                rag_context = retriever.retrieve_for_chat(message, db_type=chat_context.get('db_type'), top_k=5)
        except Exception:
            pass
        
        if rag_context:
            prompt = f"{prompt}\n\n{rag_context}\n\n请结合上述知识库内容回答用户的问题。"
        else:
            prompt = f"{prompt}\n\n（本次未检索到相关知识库文档，请基于自身知识回答）"
        
        # SSE 生成器（使用 queue + thread 实现真正的流式输出）
        import threading
        from queue import Queue

        def generate():
            q = Queue()
            full_chunks = []
            import sys

            print(f'[AI Stream] 后端启动, backend={backend}, model={cfg.get("model", cfg.get("online_model", "unknown"))}', flush=True)
            print(f'[AI Stream] prompt长度={len(prompt)}, system_prompt长度={len(system_prompt)}', flush=True)

            def stream_callback(chunk):
                """LLM 流式回调：将 chunk 放入队列"""
                full_chunks.append(chunk)
                q.put(('chunk', chunk))
                print(f'[AI Stream] chunk: {chunk!r}', flush=True)

            def run_llm():
                """在子线程中调用 LLM"""
                try:
                    print(f'[AI Stream] 开始调用 _call_llm...', flush=True)
                    result = _call_llm(prompt, system_prompt, stream_callback=stream_callback)
                    print(f'[AI Stream] _call_llm 返回: result={result!r}, len(full_chunks)={len(full_chunks)}', flush=True)
                    q.put(('done', result))
                except Exception as e:
                    print(f'[AI Stream] _call_llm 异常: {e}', file=sys.stderr, flush=True)
                    import traceback
                    traceback.print_exc()
                    q.put(('error', str(e)))

            # 启动 LLM 调用线程
            t = threading.Thread(target=run_llm, daemon=True)
            t.start()

            # 发送开始标记
            yield f"data: {json.dumps({'type': 'start'})}\n\n"

            # 从队列读取 chunk 并流式发送
            while True:
                msg_type, data = q.get()
                if msg_type == 'chunk':
                    chunk_data = json.dumps({'type': 'chunk', 'content': data}, ensure_ascii=False)
                    yield f"data: {chunk_data}\n\n"
                elif msg_type == 'done':
                    # 保存会话历史
                    full_text = ''.join(full_chunks) if full_chunks else (data or '')

                    # Fallback：如果流式返回空内容，尝试非流式调用
                    if not full_text.strip() and not str(data or '').startswith('['):
                        print(f'[AI Stream] 流式返回空内容, 执行 fallback 非流式调用...', flush=True)
                        try:
                            fallback_result = _call_llm(prompt, system_prompt, stream_callback=None)
                            print(f'[AI Stream] fallback 返回: {fallback_result!r}', flush=True)
                            if fallback_result and not fallback_result.startswith('['):
                                # 将完整结果作为单个 chunk 发送
                                fb_chunk = json.dumps({'type': 'chunk', 'content': fallback_result}, ensure_ascii=False)
                                yield f"data: {fb_chunk}\n\n"
                                full_text = fallback_result
                        except Exception as fb_err:
                            print(f'[AI Stream] fallback 失败: {fb_err}', file=sys.stderr, flush=True)
                            if not full_text:
                                full_text = f'[AI 生成失败，请检查 Ollama 服务是否正常运行]'

                    print(f'[AI Stream] 完成, full_text长度={len(full_text)}, 内容预览: {full_text[:200]!r}', flush=True)
                    _add_to_history(session_id, 'user', message)
                    _add_to_history(session_id, 'ai', full_text)
                    # 发送完成标记
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    break
                elif msg_type == 'error':
                    error_data = json.dumps({'type': 'error', 'message': data}, ensure_ascii=False)
                    yield f"data: {error_data}\n\n"
                    break

            t.join(timeout=5)
        
        return Response(generate(), mimetype='text/event-stream')
    
    except Exception as e:
        print(f'[AI Stream] 顶层异常: {e}', file=sys.stderr, flush=True)
        error_json = json.dumps({'type': 'error', 'message': str(e)})
        return Response(f"data: {error_json}\n\n", mimetype='text/event-stream')


@app.route('/api/chat', methods=['POST'])
def api_chat():
    """处理自然语言请求：支持知识问答和巡检执行两种模式（v2.6.2 支持上下文感知）"""
    try:
        data = request.get_json() or {}
        message = data.get('message', '')
        session_id = data.get('session_id', 'default')

        # v2.6.2：提取前端上下文
        chat_context = {
            'page': data.get('page', 'unknown'),
            'datasource_id': data.get('datasource_id', ''),
            'datasource_name': data.get('datasource_name', ''),
            'db_type': data.get('db_type', ''),
            'sql_content': data.get('sql_content', ''),
            'template_id': data.get('template_id', None),
        }

        if not message:
            return jsonify({'ok': False, 'type': 'error', 'message': '请输入您的问题'})

        # 0. 清空对话特殊指令
        if message.strip() in ('/clear', '/清空', '/new'):
            _clear_chat_session(session_id)
            return jsonify({
                'ok': True,
                'type': 'text',
                'message': '[OK] 对话已清空，开始新的对话。',
                'cleared': True,
            })

        # 0.5 平台数据查询意图（优先于问答/巡检分类）
        # 例如「列一下所有数据源」应直接查平台返回清单，而非交给 LLM 泛答。
        platform_reply = _try_platform_query(message)
        if platform_reply is not None:
            return jsonify({
                'ok': True,
                'type': 'qa',
                'message': platform_reply,
                'rag_used': False,
                'rag_disabled': False,
                'platform_query': True,
            })

        # 0.6 分类意图：智能诊断 / 启动工作流 / 巡检执行 / 知识问答
        chat_intent = _classify_chat_intent(message)

        # ─── 智能诊断模式（贯通诊断中心）───
        if chat_intent == 'diagnose':
            return _handle_diagnose_nonstream(message, chat_context)

        # ─── 启动工作流模式（贯通工作流编排）───
        if chat_intent == 'workflow':
            return _handle_workflow_nonstream(message, chat_context)

        # ─── 知识问答模式 ───
        if chat_intent == 'qa':
            qa_db_type = None
            # 尝试从消息中提取 db_type（用于 RAG 过滤）
            intent = parse_intent(message)
            qa_db_type = intent.get('db_type')
            if qa_db_type == 'unknown':
                qa_db_type = None

            result = _answer_chat_qa(session_id, message, db_type=qa_db_type, context=chat_context)
            resp = {
                'ok': True,
                'type': 'qa',
                'message': result['answer'],
                'rag_used': result['rag_used'],
                'rag_disabled': result['rag_disabled'],
            }
            return jsonify(resp)

        # ─── 巡检执行模式（原有逻辑）───
        # 1. 解析意图
        intent = parse_intent(message)
        db_type = intent.get('db_type', 'unknown')
        db_name = intent.get('db_name', '')
        scope = intent.get('scope', 'all')
        need_report = intent.get('need_report', scope == 'all')

        # 2. 解析候选数据源并确认（AI 助手巡检：先列出候选让用户确认，防多数据源串库）
        ds = None
        matched_name = None  # 记录实际匹配到的数据源名称

        # 2.0 候选按钮点选回传：显式 instance_id 优先，直接取实例，跳过名称模糊解析
        # （防止 LLM 对「巡检 <名称>」解析漂移导致再次列出全部候选）
        explicit_id = str(data.get('instance_id') or '').strip()
        if explicit_id:
            try:
                from modules.pro import get_instance_manager as _gim
                inst = _gim().get_instance_decrypted(explicit_id)
            except Exception:
                inst = None
            if inst:
                ds = inst
                matched_name = ds.get('name') or ''
                db_type = ds.get('db_type') or db_type

        if not ds:
            # 2.1 意图解析兜底：候选按钮回传的 db_name 优先于 LLM 解析结果
            if not db_name:
                db_name = str(data.get('db_name') or '').strip()
            candidates = _resolve_inspection_candidates(db_name, db_type)

            if len(candidates) == 1:
                try:
                    from modules.pro import get_instance_manager
                    _im = get_instance_manager()
                    inst = _im.get_instance_decrypted(candidates[0]['id']) or candidates[0]
                except Exception:
                    inst = candidates[0]
                if inst:
                    ds = inst
                    matched_name = ds.get('name') or db_name
                    # 以匹配到的实例真实类型为准，避免 LLM 误判类型导致逻辑错配/串库
                    db_type = ds.get('db_type') or db_type
            elif len(candidates) > 1:
                # 多个候选：全部列出让用户确认，绝不静默选错（candidates 带 id，点选回传直接命中）
                detail = '；'.join('%s（%s %s:%s）' % (c['name'], c['db_type'], c['host'], c['port'])
                                   for c in candidates)
                return jsonify({
                    'ok': False,
                    'type': 'ask',
                    'message': u'🔍 匹配到 %d 个候选数据源，请确认要巡检哪一个：%s' % (len(candidates), detail),
                    'intent': intent,
                    'candidates': candidates,
                })

        if not ds:
            # 尝试从请求体获取连接参数
            ds = {
                'host': data.get('host', ''),
                'port': data.get('port', 3306),
                'user': data.get('user', ''),
                'password': data.get('password', ''),
                'database': data.get('database', ''),
                'service_name': data.get('service_name', ''),
                'sid': data.get('sid', ''),
            }

        # 如果既没有匹配到数据源，也没有提供连接信息，返回提示
        if not ds or not ds.get('host'):
            # 仍未确定：列出全部已配置数据源供用户选择
            all_insts = _resolve_inspection_candidates('', 'unknown')
            if all_insts:
                return jsonify({
                    'ok': False,
                    'type': 'ask',
                    'message': u'⚠️ 未匹配到巡检目标。已配置的数据源有：' + '、'.join(i['name'] for i in all_insts) + '。请指定要巡检的数据源名称。',
                    'intent': intent,
                    'candidates': all_insts,
                })
            return jsonify({
                'ok': False,
                'type': 'error',
                'message': _t('webui.chat_ask_no_name'),
                'intent': intent,
            })

        # 3. 根据 scope 执行查询或启动巡检
        if scope in ('connection_count', 'lock_wait', 'slow_queries') and not need_report:
            # 简单查询，直接返回文本
            result = execute_simple_query(ds, db_type, scope)
            return jsonify({
                'ok': True,
                'type': 'text',
                'message': result,
                'intent': intent,
            })
        else:
            # 全库巡检，启动任务
            task_id = str(uuid.uuid4())

            # 构建 db_info 格式（与现有逻辑一致）
            db_info = {
                'ip': ds.get('host', ''),
                'port': int(ds.get('port', 3306)),
                'user': ds.get('user', ''),
                'password': ds.get('password', ''),
                'database': ds.get('database') or ('highgo' if db_type == 'hgdb' else ('ivorysql' if db_type == 'ivorysql' else ('postgres' if db_type == 'pg' else ('DAMENG' if db_type == 'dm' else '')))),
                'service_name': ds.get('service_name') or ds.get('sid'),
                'name': ds.get('name', db_name or ds.get('host', '')),
            }
            # SQL Server (JDBC) 双轨驱动参数透传
            if db_type == 'sqlserver_jdbc':
                # 旧实例缺失该字段时缺省走 jdbc（显式配置的 odbc/auto 仍保留）
                db_info['connection_mode'] = ds.get('connection_mode') or 'jdbc'
                db_info['jdbc_url'] = ds.get('jdbc_url') or ''
                db_info['encrypt'] = bool(ds.get('encrypt', False))
                db_info['trust_server_certificate'] = bool(ds.get('trust_server_certificate', True))

            inspector_name = data.get('inspector_name', 'Jack')

            tasks[task_id] = {
                'id': task_id,
                'db_type': db_type,
                'db_info': db_info,
                'inspector': inspector_name,
                'status': 'running',
                'started_at': datetime.datetime.now().isoformat(),
            }

            # 统一分发：补 _db_type + JVM 类型走子进程，避免「正在巡检」永远不结束
            _start_chat_inspection_task(task_id, db_type, db_info, inspector_name)

            return jsonify({
                'ok': True,
                'type': 'report',
                'task_id': task_id,
                'message': f'已启动 {db_name or db_type} 的巡检任务，请稍候...',
                'intent': intent,
                'matched_datasource': {
                    'name': ds.get('name', ''),
                    'host': ds.get('host', ''),
                    'port': ds.get('port', ''),
                    'db_type': db_type,
                },
            })

    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stdout)
        return jsonify({'ok': False, 'type': 'error', 'message': f'处理失败: {e}'})


@app.route('/api/chat/task/<task_id>')
def api_chat_task_status(task_id):
    """查询聊天巡检任务状态"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'ok': False, 'error': '任务不存在'}), 404

    offset = int(request.args.get('offset', 0))
    log_list = task.get('log', [])

    result = {
        'ok': True,
        'status': task.get('status', 'running'),
        'log': log_list[offset:],
        'offset': len(log_list),
    }

    # 如果任务完成，添加报告信息
    if task.get('status') == 'done' and task.get('report_file'):
        result['report_file'] = task.get('report_file')
        result['report_name'] = task.get('report_name', 'report.docx')

    # 如果任务出错，附加错误信息
    if task.get('status') == 'error' and task.get('error_msg'):
        result['error_msg'] = task.get('error_msg')

    return jsonify(result)


# ══════════════════════════════════════════════════════════════
#  巡检结果 API
# ══════════════════════════════════════════════════════════════

@app.route('/api/inspection/<task_id>/datasource', methods=['GET'])
def api_inspection_datasource(task_id):
    """获取巡检任务的数据源信息"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
    except ImportError:
        return jsonify({'ok': False, 'error': 'Pro 模块未安装'})

    # 获取任务信息
    task = get_task(task_id)
    if not task:
        return jsonify({'ok': False, 'error': '任务不存在'})

    datasource_id = task.get('datasource_id')
    if not datasource_id:
        return jsonify({'ok': False, 'error': '任务无数据源信息'})

    # 获取数据源详情
    datasource = im.get_instance_decrypted(datasource_id)
    if not datasource:
        return jsonify({'ok': False, 'error': '数据源不存在'})

    return jsonify({
        'ok': True,
        'datasource_id': datasource_id,
        'datasource': {
            'name': datasource.get('name', ''),
            'db_type': datasource.get('db_type', ''),
            'host': datasource.get('host', ''),
            'port': datasource.get('port', 0)
        }
    })


@app.route('/api/inspection/<task_id>/issues', methods=['GET'])
def api_inspection_issues(task_id):
    """获取巡检发现的问题列表（含 fix_sql）"""
    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
    except ImportError:
        return jsonify({'ok': False, 'error': 'Pro 模块未安装'})

    # 获取任务信息
    task = get_task(task_id)
    if not task:
        return jsonify({'ok': False, 'error': '任务不存在'})

    # 从任务上下文中获取 issues
    issues = task.get('auto_analyze', [])
    return jsonify({'ok': True, 'issues': issues})


# ══════════════════════════════════════════════════════════════
#  SocketIO 事件
# ══════════════════════════════════════════════════════════════

@socketio.on('connect')
def on_connect():
    pass

@socketio.on('join')
def on_join(data):
    task_id = data.get('task_id')
    if task_id:
        join_room(task_id)
        socketio.emit('log', {'msg': _t('webui.ws_connected_waiting').format(ts=_ts())}, room=task_id)


# ══════════════════════════════════════════════════════════════
#  远程终端 Socket.IO 事件
# ══════════════════════════════════════════════════════════════

# 活跃终端会话: {sid: {'ssh': SSHClient, 'channel': Channel, 'thread': Thread, 'instance_id': str}}
_remote_sessions = {}
_remote_sessions_lock = threading.Lock()
# 最新连接请求令牌：防止「快速重连/断开」时迟到的旧连接覆盖新会话
_connect_tokens = {}


def _remote_shell_worker(sid, instance_id, ssh_host, ssh_port, ssh_user, ssh_password, ssh_key_file, token):
    """在原生线程中执行 paramiko SSH 连接与读取循环。

    源码模式未打 gevent monkey patch，paramiko 的 socket IO 会阻塞 gevent hub；
    因此远程终端的阻塞操作必须放到原生线程，避免卡死整个 WebSocket 事件循环。
    """
    import paramiko
    import time

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        if ssh_key_file and os.path.isfile(ssh_key_file):
            client.connect(hostname=ssh_host, port=ssh_port, username=ssh_user,
                           key_filename=ssh_key_file, timeout=10,
                           look_for_keys=False, allow_agent=False,
                           disabled_algorithms={'pubkeys': ['ssh-rsa']})
        elif ssh_password:
            client.connect(hostname=ssh_host, port=ssh_port, username=ssh_user,
                           password=ssh_password, timeout=10,
                           look_for_keys=False, allow_agent=False,
                           disabled_algorithms={'pubkeys': ['ssh-rsa']})
        else:
            socketio.emit('remote_shell_status', {'status': 'error', 'msg': 'SSH 密码或密钥文件为空'}, room=sid)
            return
    except Exception as e:
        socketio.emit('remote_shell_status', {'status': 'error', 'msg': f'SSH 连接失败: {e}'}, room=sid)
        return

    try:
        channel = client.invoke_shell(term='xterm', width=120, height=30)
    except Exception as e:
        socketio.emit('remote_shell_status', {'status': 'error', 'msg': f'打开 SSH Shell 失败: {e}'}, room=sid)
        client.close()
        return

    # 注册会话：必须在通知前端 connected 之前完成，否则前端首条输入会因查不到会话而丢失。
    # e42816f 改为原生线程后漏掉这一步，导致 input/resize/disconnect 全是空操作。
    session = {
        'ssh': client,
        'channel': channel,
        'thread': threading.current_thread(),
        'instance_id': instance_id,
    }
    with _remote_sessions_lock:
        # 连接期间用户若已断开或重连，本次迟到连接直接丢弃，不覆盖新会话
        if _connect_tokens.get(sid) != token:
            client.close()
            return
        _remote_sessions[sid] = session

    # 通知前端已连接
    socketio.emit('remote_shell_status', {'status': 'connected', 'msg': f'已连接 {ssh_user}@{ssh_host}:{ssh_port}'}, room=sid)

    # 读取循环：在原生线程中阻塞读取不影响 gevent 事件循环
    while True:
        if channel.closed:
            break
        if channel.recv_ready():
            try:
                recv_data = channel.recv(4096).decode('utf-8', errors='replace')
                socketio.emit('remote_shell_output', {'data': recv_data}, room=sid)
            except Exception:
                break
        time.sleep(0.05)

    # 连接断开清理：只清理自己注册的会话。
    # 若期间用户重连，旧线程退出时不能误关新会话，否则表现为「一连上就断」。
    with _remote_sessions_lock:
        if _remote_sessions.get(sid) is session:
            _remote_sessions.pop(sid, None)
        else:
            session = None
    if session:
        try:
            session['channel'].close()
        except Exception:
            pass
        try:
            session['ssh'].close()
        except Exception:
            pass
    socketio.emit('remote_shell_status', {'status': 'disconnected', 'msg': '连接已断开'}, room=sid)


@socketio.on('remote_shell_connect')
def on_remote_shell_connect(data):
    """SSH 连接远程服务器（前置校验后交给原生线程执行阻塞 IO）"""
    instance_id = data.get('instance_id', '')
    if not instance_id:
        socketio.emit('remote_shell_status', {'status': 'error', 'msg': '缺少实例 ID'}, room=request.sid)
        return

    try:
        from modules.pro import get_instance_manager
        im = get_instance_manager()
        inst = im.get_instance_decrypted(instance_id)
        if not inst:
            socketio.emit('remote_shell_status', {'status': 'error', 'msg': '数据源不存在'}, room=request.sid)
            return
        if not inst.get('ssh_enabled'):
            socketio.emit('remote_shell_status', {'status': 'error', 'msg': '该数据源未启用 SSH'}, room=request.sid)
            return

        ssh_host = inst.get('ssh_host', '')
        ssh_port = int(inst.get('ssh_port', 22))
        ssh_user = inst.get('ssh_user', '')
        ssh_password = inst.get('ssh_password', '') or ''
        ssh_key_file = inst.get('ssh_key_file', '') or ''

        sid = request.sid
        token = uuid.uuid4().hex

        # 关闭已有会话并作废旧令牌（在主线程/gevent 协程中执行，避免跨线程操作 dict）
        with _remote_sessions_lock:
            old = _remote_sessions.pop(sid, None)
            _connect_tokens[sid] = token
        if old:
            try:
                old['channel'].close()
                old['ssh'].close()
            except Exception:
                pass
            old['thread'].join(timeout=3)

        # 在原生线程中执行 paramiko 阻塞连接，避免卡死 gevent hub
        t = threading.Thread(
            target=_remote_shell_worker,
            args=(sid, instance_id, ssh_host, ssh_port, ssh_user, ssh_password, ssh_key_file, token),
            daemon=True
        )
        t.start()

    except Exception as e:
        import traceback
        traceback.print_exc()
        socketio.emit('remote_shell_status', {'status': 'error', 'msg': str(e) or 'SSH 连接异常'}, room=request.sid)


@socketio.on('remote_shell_input')
def on_remote_shell_input(data):
    """接收前端终端输入，发送到 SSH channel"""
    sid = request.sid
    with _remote_sessions_lock:
        session = _remote_sessions.get(sid)
    if session:
        try:
            session['channel'].send(data.get('data', ''))
        except Exception:
            pass


@socketio.on('remote_shell_resize')
def on_remote_shell_resize(data):
    """终端窗口大小调整"""
    sid = request.sid
    with _remote_sessions_lock:
        session = _remote_sessions.get(sid)
    if not session:
        return
    try:
        cols = int(data.get('cols', 80))
        rows = int(data.get('rows', 24))
        session['channel'].resize_pty(width=cols, height=rows)
    except Exception:
        pass


@socketio.on('remote_shell_disconnect')
def on_remote_shell_disconnect():
    """断开 SSH 连接"""
    sid = request.sid
    with _remote_sessions_lock:
        _connect_tokens.pop(sid, None)   # 作废正在进行中的连接，避免迟到连接复活
        session = _remote_sessions.pop(sid, None)
    if session:
        try:
            session['channel'].close()
            session['ssh'].close()
        except Exception:
            pass
        session['thread'].join(timeout=3)
    # 连接尚未建立时也要回执，否则前端会永远停在「连接中...」
    socketio.emit('remote_shell_status', {'status': 'disconnected', 'msg': '已断开'}, room=sid)


@socketio.on('disconnect')
def on_disconnect():
    """前端断开时清理 SSH 会话"""
    sid = request.sid
    with _remote_sessions_lock:
        _connect_tokens.pop(sid, None)
        session = _remote_sessions.pop(sid, None)
    if session:
        try:
            session['channel'].close()
            session['ssh'].close()
        except Exception:
            pass
        session['thread'].join(timeout=3)


def _setup_driver_paths():
    """自动配置数据库客户端驱动 PATH，让 yasdb/oracle 能找到底层 C 库。
    
    驱动目录结构（按平台子目录组织）：
      drivers/yashandb/lib/
        windows-x64/   yascli.dll + 依赖
        windows-x86/   yascli.dll + 依赖（32位 Python）
        linux-x64/     libyascli.so
        linux-arm/     libyascli.so
      drivers/oracle_client/
        windows-x64/
        linux-x64/
        ...
    """
    base_dir = Path(__file__).resolve().parent
    drivers_dir = base_dir / 'drivers'

    system = platform.system().lower()
    is_windows = system == 'windows'
    machine = platform.machine().lower()

    # 精确判断平台+位数（yashandb 和 oracle 均需区分）
    if is_windows:
        # struct.calcsize('P') 返回指针字节数，8=64位，4=32位
        import struct
        bits = struct.calcsize('P') * 8
        yasdb_plat = 'windows-x64' if bits == 64 else 'windows-x86'
        oracle_plat = 'windows_x64' if bits == 64 else 'windows_x86'
    elif system == 'linux':
        if machine in ('aarch64', 'arm64', 'armv8l'):
            yasdb_plat = 'linux-arm'
            oracle_plat = 'linux_arm'
        else:
            yasdb_plat = 'linux-x64'
            oracle_plat = 'linux_x64'
    elif system == 'darwin':
        if machine in ('arm64', 'aarch64'):
            yasdb_plat = 'darwin-arm64'
            oracle_plat = 'darwin_arm64'
        else:
            yasdb_plat = 'darwin-x64'
            oracle_plat = 'darwin_x64'
    else:
        return

    def _add_path(dirpath):
        """将目录加入 DLL/SO 搜索路径"""
        if not dirpath.exists():
            return
        if is_windows:
            try:
                os.add_dll_directory(str(dirpath))
            except Exception:
                pass
            os.environ['PATH'] = str(dirpath) + os.pathsep + os.environ.get('PATH', '')
        else:
            os.environ['LD_LIBRARY_PATH'] = str(dirpath) + ':' + os.environ.get('LD_LIBRARY_PATH', '')

    # Oracle Instant Client
    _add_path(drivers_dir / 'oracle_client' / oracle_plat)

    # YashanDB Client
    # yacli.py (ctypesgen 生成) 在模块级别执行 load_library("yascli")，
    # 它有自己的 DLL 搜索逻辑，不受 PATH 或 os.add_dll_directory 影响。
    # 搜索顺序：other_dirs → yacli.py 同目录 → find_library → 平台路径 → CWD
    # 由于模块级加载无法提前调用 add_library_search_dirs，
    # 解决方案：将 DLL/SO 复制到 yacli.py 同目录下
    #
    # 目录结构：drivers/yashandb/lib/<platform>/lib/*.dll（解压后含 bin/include/lib 三级）
    # 真正的库文件在平台子目录下的 lib/ 里，例如：
    #   drivers/yashandb/lib/windows-x64/lib/yascli.dll
    yashandb_lib = drivers_dir / 'yashandb' / 'lib' / yasdb_plat / 'lib'
    if yashandb_lib.exists():
        # 查找 yacli.py 的安装目录
        yacli_dir = None
        for p in sys.path:
            candidate = os.path.join(p, 'yasdb', 'libs')
            if os.path.exists(os.path.join(candidate, 'yacli.py')):
                yacli_dir = candidate
                break
        if yacli_dir:
            import shutil
            # Windows: 复制 .dll；Linux: 复制 .so*
            patterns = ['*.dll'] if is_windows else ['*.so', '*.so.*']
            for pat in patterns:
                for lib_file in yashandb_lib.glob(pat):
                    dst = os.path.join(yacli_dir, lib_file.name)
                    if not os.path.exists(dst):
                        try:
                            shutil.copy2(str(lib_file), dst)
                            print(f'[RaccoonX] YashanDB: copied {lib_file.name} -> {dst}')
                        except Exception as e:
                            print(f'[RaccoonX] YashanDB: failed to copy {lib_file.name}: {e}')
        # 同时加入 PATH（部分依赖 DLL 不在 yacli.py 目录，靠 PATH 兜底）
        _add_path(yashandb_lib)


# GBase JDBC 驱动解析统一走 modules.entrypoints.main_gbase.resolve_gbase_driver()，
# 旧的 _get_gbase_driver() 兼容封装已无调用点，已移除。


# ── 数据管理 API ───────────────────────────────────────────

# ── 巡检评分历史：首页统计与近一年日历的统一数据源 ──────────────
# 历史上存在两套口径：data/history.db::snapshots 只存趋势快照（health_status
# 文本、无数值评分），data/pro_data/pro_history.db::inspection_history 才是每次
# 巡检的真实评分记录。首页「累计巡检次数」与巡检日历统一以评分历史为准，避免
# 同一屏出现「累计 18 次」却画出 56 天的矛盾。
def _inspection_score_rows(since=None):
    """读取评分历史记录。

    since 为 'YYYY-MM-DD' 时只取该日及之后，None 取全部。
    返回 None 表示评分历史库不存在或不可用（调用方回退旧口径）。

    关于可见性：inspection_history.instance_id 由 md5(db_type-host-port)
    生成，与 pro_data/instances.db 的主键（uuid 片段）不同源，实测本机
    28 个历史实例与 9 个当前实例交集为 0，且历史表没有 owner/scope 字段，
    因此无法可靠按身份过滤——按 id 过滤会把全部历史误杀（这也是
    /api/pro/history 未带 instance_id 时的既有缺陷）。这里沿用 /api/home_stats、
    /api/pro/dashboard、/api/pro/health-score 既有的「本机全局聚合」口径，
    不新增过滤维度，也不声称已解决多租户隔离；彻底方案是给历史表补
    owner/scope 并在写入时回填真实实例主键，属独立改造。
    """
    db_path = str(paths.PRO_DATA_DIR / 'pro_history.db')
    if not os.path.exists(db_path):
        return None
    sql = ("SELECT substr(inspect_time,1,10) AS day, instance_id, instance_name, "
           "db_type, health_score, risk_count, risk_level FROM inspection_history")
    params = []
    if since:
        # 直接用列范围比较（inspect_time 为 ISO 字符串），可用 idx_insp_history_time
        # 索引；写成 substr(...) >= ? 会让索引失效并触发全表扫描。
        sql += " WHERE inspect_time >= ?"
        params.append(since)
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(sql, params)]
        conn.close()
        return rows
    except Exception:
        return None


@app.route('/api/home_stats', methods=['GET'])
def api_home_stats():
    """首页综合统计：巡检次数、备份信息、基线条数、数据源等"""
    result = {
        'inspection_by_db': {},      # 各库巡检总次数
        'inspection_total': 0,
        'server_inspection_total': 0,
        'backup_count': 0,
        'backup_latest': None,
        'baseline_by_db': {},         # 各库基线条数
        'baseline_total': 0,
        'datasource_by_db': {},       # 各库数据源数
        'datasource_total': 0,
        'scheduled_jobs': 0,
        'scheduled_active': 0,
        'rag_docs': 0,
        'rag_chunks': 0,
        'template_count': 0,
    }
    try:
        # 运行时数据目录统一走中央路径：frozen 下为 <exe>/_internal/data，
        # 与各写入方（dal / server.inspect / db_history / 插件）保持一致。
        # 1. 巡检次数：统一取评分历史（pro_history.db::inspection_history）。
        #    它是每次巡检的真实记录，且与首页巡检日历同源；旧 snapshots 只是趋势
        #    快照（无数值评分），仅在评分历史库不存在时作为兼容回退。
        score_rows = _inspection_score_rows()
        if score_rows is not None:
            result['inspection_total'] = len(score_rows)
            try:
                from modules.driver_registry import normalize_db_type
            except Exception:
                normalize_db_type = lambda v: (v or '').replace('_jdbc', '')
            by_db = {}
            for _r in score_rows:
                # 库型判定必须先归一化：_jdbc 只是连接实现方式，hgdb 需映射到 highgo
                try:
                    _key = normalize_db_type(_r.get('db_type')) or 'unknown'
                except Exception:
                    _key = str(_r.get('db_type') or 'unknown')
                by_db[_key] = by_db.get(_key, 0) + 1
            result['inspection_by_db'] = dict(sorted(by_db.items()))
            result['inspection_total_source'] = 'score_history'
        else:
            # 兼容回退：老版本 / 评分历史库缺失时沿用 snapshots 口径
            history_db = str(paths.DATA_DIR / 'history.db')
            if os.path.exists(history_db):
                conn = sqlite3.connect(history_db)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) as cnt FROM snapshots")
                row = cur.fetchone()
                result['inspection_total'] = row['cnt'] if row else 0
                cur.execute("""
                    SELECT hi.db_type, COUNT(s.id) as cnt
                    FROM snapshots s
                    JOIN history_instances hi ON s.instance_key = hi.key
                    GROUP BY hi.db_type
                """)
                for r in cur.fetchall():
                    result['inspection_by_db'][r['db_type']] = r['cnt']
                conn.close()

        # 2. 服务器巡检次数
        server_db = str(paths.DATA_DIR / 'server_history.db')
        if os.path.exists(server_db):
            try:
                conn = sqlite3.connect(server_db)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) as cnt FROM server_inspection_history")
                row = cur.fetchone()
                result['server_inspection_total'] = row['cnt'] if row else 0
                conn.close()
            except Exception:
                pass

        # 3. 备份信息
        try:
            from modules.web.data_manager import list_backups
            backups = list_backups()
            result['backup_count'] = len(backups)
            if backups:
                result['backup_latest'] = backups[0].get('name')
        except Exception:
            pass

        # 4. 基线配置
        inspection_db = str(INSPECTION_DB)
        if os.path.exists(inspection_db):
            conn = sqlite3.connect(inspection_db)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("""
                SELECT db_type, COUNT(*) as cnt
                FROM inspection_baseline
                GROUP BY db_type
            """)
            for r in cur.fetchall():
                result['baseline_by_db'][r['db_type']] = r['cnt']
            cur.execute("SELECT COUNT(*) as cnt FROM inspection_baseline")
            row = cur.fetchone()
            result['baseline_total'] = row['cnt'] if row else 0
            conn.close()

        # 5. 数据源（Pro版）
        try:
            from modules.pro import get_instance_manager
            im = get_instance_manager()
            stats = im.get_statistics()
            result['datasource_total'] = stats.get('total_instances', 0)
            result['datasource_by_db'] = {
                'mysql': stats.get('mysql', 0),
                'pg': stats.get('pg', 0),
                'oracle': stats.get('oracle', 0),
                'sqlserver': stats.get('sqlserver', 0),
                'dm': stats.get('dm', 0),
                'tidb': stats.get('tidb', 0),
            }
        except Exception:
            pass

        # 6. 定时任务
        try:
            from modules.web.app import _get_scheduler
            sm = _get_scheduler()
            jobs = sm.list_jobs()
            result['scheduled_jobs'] = len(jobs)
            result['scheduled_active'] = sum(1 for j in jobs if j.get('enabled'))
        except Exception:
            pass

        # 7. RAG 知识库
        try:
            from modules.web.app import _get_rag_manager
            mgr = _get_rag_manager()
            if mgr:
                docs = mgr.list_documents()
                result['rag_docs'] = len(docs)
                result['rag_chunks'] = sum(d.get('chunks', 0) for d in docs)
        except Exception:
            pass

        # 8. 巡检模板（含各模板章节数）
        if os.path.exists(inspection_db):
            conn = sqlite3.connect(inspection_db)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) as cnt FROM inspection_template")
            row = cur.fetchone()
            result['template_count'] = row['cnt'] if row else 0

            # 巡检项总数：模板里实际执行的查询条目数，与官网「839+ 巡检规则」同口径。
            # 注意与 rule_engine_total（YAML 告警规则）是两套口径，不可混用，也不相加。
            cur.execute("SELECT COUNT(*) as cnt FROM inspection_query")
            qrow = cur.fetchone()
            result['inspection_query_total'] = qrow['cnt'] if qrow else 0

            # 各模板章节数
            cur.execute("""
                SELECT t.id, t.template_name_zh, t.db_type, COUNT(c.id) as chapter_count
                FROM inspection_template t
                LEFT JOIN inspection_chapter c ON t.id = c.template_id
                GROUP BY t.id
                ORDER BY t.db_type, t.id
            """)
            result['template_chapters'] = [
                {'id': r['id'], 'name': r['template_name_zh'],
                 'db_type': r['db_type'], 'chapters': r['chapter_count']}
                for r in cur.fetchall()
            ]
            conn.close()

        # 9. 规则引擎统计
        try:
            from modules.pro.rule_engine import get_rule_engine
            engine = get_rule_engine()
            all_rules = engine.builtin_rules + engine.custom_rules
            result['rule_engine_total'] = len(all_rules)
            result['rule_builtin_count'] = len(engine.builtin_rules)
            result['rule_custom_count'] = len(engine.custom_rules)
            # 按库型统计「可应用规则数」：动态取规则自身声明的 db_types，
            # 不再用固定别名列表（会漏掉 oceanbase / mongodb / db2 / redis 等新增库型）。
            # _jdbc 只是连接实现方式，按 driver_registry.normalize_db_type 归一；
            # 同一条规则声明了 oracle 与 oracle_jdbc 时只计一次，避免别名重复。
            # 注意：一条规则可适用多个库型，因此本字典之和是「库型×规则」分布，
            # 不等于规则总数；总数一律取 rule_engine_total，切勿对字典求和当总数。
            from collections import Counter
            from modules.driver_registry import normalize_db_type
            rule_by_db = Counter()
            for rule in all_rules:
                seen = set()
                for dt in (rule.get('db_types') or []):
                    key = normalize_db_type(dt)
                    if key and key not in seen:
                        seen.add(key)
                        rule_by_db[key] += 1
            result['rule_engine_by_db'] = dict(sorted(rule_by_db.items()))
        except Exception:
            result['rule_engine_total'] = 0
            result['rule_builtin_count'] = 0
            result['rule_custom_count'] = 0
            result['rule_engine_by_db'] = {}

    except Exception as e:
        pass

    return jsonify({'success': True, 'stats': result})


@app.route('/api/home/inspection_calendar', methods=['GET'])
def api_home_inspection_calendar():
    """近一年巡检日历：按日聚合，色块取当日最差健康评分（保守口径）。

    返回 items 只包含「有巡检」的日期，灰色空日由前端补齐；一次巡检都不会
    落库时返回空 items，前端负责显示空态引导。
    """
    try:
        days = max(30, min(366, int(request.args.get('days', 365))))
    except (TypeError, ValueError):
        days = 365
    today = datetime.date.today()
    since_day = today - datetime.timedelta(days=days - 1)
    # 前端固定 53 周 × 7 天网格，起点对齐到周日；查询窗口与网格起点用同一个
    # 值，否则网格最左一列会出现「当天有巡检却画成灰格」的边界遗漏。
    since_day -= datetime.timedelta(days=(since_day.weekday() + 1) % 7)
    since = since_day.isoformat()
    rows = _inspection_score_rows(since)
    if rows is None:
        return jsonify({
            'ok': False, 'error_code': 'SCORE_HISTORY_UNAVAILABLE',
            'error': '评分历史不可用', 'items': [], 'days': days,
            'since': since, 'until': today.isoformat(),
        })

    by_day = {}
    for r in rows:
        day = r.get('day')
        if not day:
            continue
        try:
            score = float(r.get('health_score') if r.get('health_score') is not None else 100)
        except (TypeError, ValueError):
            score = 100.0
        item = by_day.get(day)
        if item is None:
            item = {
                'date': day, 'count': 0, 'min_score': score,
                '_sum': 0.0, 'risk_count': 0,
                'worst_instance': '', 'worst_db_type': '',
            }
            by_day[day] = item
        item['count'] += 1
        item['_sum'] += score
        try:
            item['risk_count'] += int(r.get('risk_count') or 0)
        except (TypeError, ValueError):
            pass
        # 当日多次巡检取最差一次定色，避免一次好巡检掩盖同日的严重异常
        if score <= item['min_score']:
            item['min_score'] = score
            item['worst_instance'] = r.get('instance_name') or ''
            item['worst_db_type'] = r.get('db_type') or ''

    items = []
    for day in sorted(by_day):
        it = by_day[day]
        it['avg_score'] = round(it['_sum'] / it['count'], 1)
        it['min_score'] = round(it['min_score'], 1)
        del it['_sum']
        items.append(it)

    return jsonify({
        'ok': True, 'days': days, 'since': since, 'until': today.isoformat(),
        'active_days': len(items),
        'total_inspections': sum(i['count'] for i in items),
        'items': items,
    })


@app.route('/api/data_management/files', methods=['GET'])
def api_data_management_files():
    """获取数据文件信息"""
    try:
        from modules.web.data_manager import get_data_files_info
        files = get_data_files_info()
        return jsonify({'success': True, 'files': files})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/api/data_management/backups', methods=['GET'])
def api_data_management_backups():
    """列出所有备份"""
    try:
        from modules.web.data_manager import list_backups
        backups = list_backups()
        return jsonify({'success': True, 'backups': backups})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/api/data_management/backup', methods=['POST'])
def api_data_management_backup():
    """创建数据备份"""
    try:
        from modules.web.data_manager import backup_data
        data = request.get_json(silent=True) or {}
        backup_name = data.get('backup_name', '')
        result = backup_data(backup_name=backup_name or None)
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/api/data_management/restore', methods=['POST'])
def api_data_management_restore():
    """从备份还原数据"""
    try:
        from modules.web.data_manager import restore_data
        data = request.get_json() or {}
        backup_name = data.get('backup_name', '')
        selected_items = data.get('selected_items')
        if not backup_name:
            return jsonify({'success': False, 'message': '请指定备份名称'})
        result = restore_data(backup_name, selected_items)
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/api/data_management/backup/<path:name>', methods=['DELETE'])
def api_data_management_delete_backup(name):
    """删除指定备份"""
    try:
        from modules.web.data_manager import delete_backup
        result = delete_backup(name)
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/api/data_management/upgrade_check', methods=['GET'])
def api_data_management_upgrade_check():
    """检测升级状态"""
    try:
        from modules.web.data_manager import check_upgrade_ready
        result = check_upgrade_ready()
        return jsonify({'success': True, **result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


# ─── 随机语录 API ───
import random as _random

_quotes_cache = None
_quotes_lock = None

def _load_quotes():
    """懒加载语录库（只加载一次）"""
    global _quotes_cache
    if _quotes_cache is not None:
        return _quotes_cache
    try:
        import json as _json
        _quotes_file = str(paths.QUOTES_JSON)
        with open(_quotes_file, 'r', encoding='utf-8') as f:
            data = _json.load(f)
        _quotes_cache = data.get('quotes', [])
    except Exception:
        _quotes_cache = []
    return _quotes_cache

@app.route('/version.json', methods=['GET'])
def api_version_json():
    """返回版本信息 JSON，供登录页动态加载版本号"""
    # PyInstaller 打包后 __file__ 指向 _internal 目录，需用 sys.executable 定位
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
        vpath = os.path.join(base, 'version.json')
    else:
        vpath = str(paths.VERSION_JSON)
    if os.path.exists(vpath):
        return send_file(vpath, mimetype='application/json')
    return jsonify({'version': 'v2.5.1'})


@app.route('/api/quotes/random', methods=['GET'])
def api_random_quote():
    """返回一条随机语录"""
    quotes = _load_quotes()
    if not quotes:
        return jsonify({'ok': False, 'msg': '语录库为空'})
    q = _random.choice(quotes)
    return jsonify({'ok': True, 'quote': q})


# ═══════════════════════════════════════════════════════════════
#  DM8 离线存储健康检查
# ═══════════════════════════════════════════════════════════════

dm8_offline_tasks = {}


@app.route('/api/dm8_offline/check', methods=['POST'])
def api_dm8_offline_check():
    """启动 DM8 离线存储健康检查（支持本地/远程 SSH）"""
    try:
        data = request.json
        db_dir = data.get('db_dir', '').strip()
        page_size = int(data.get('page_size', 0) or 0)
        host_type = data.get('host_type', 'local').strip()

        if not db_dir:
            return jsonify({'ok': False, 'msg': '请指定 DM8 数据文件目录'})

        if host_type == 'local':
            if not os.path.isdir(db_dir):
                return jsonify({'ok': False, 'msg': f'目录不存在: {db_dir}'})
        else:
            # 远程模式：验证 SSH 参数
            ssh_host = data.get('ssh_host', '').strip()
            if not ssh_host:
                return jsonify({'ok': False, 'msg': '请填写 SSH 主机地址'})

        task_id = str(uuid.uuid4())
        dm8_offline_tasks[task_id] = {
            'id': task_id,
            'db_dir': db_dir,
            'page_size': page_size,
            'host_type': host_type,
            'status': 'running',
            'started_at': datetime.datetime.now().isoformat(),
        }

        def _run_offline_check(tid, params):
            try:
                from modules.ingest.dm8_offline import (
                    DM8OfflineHealthChecker, DM8RemoteHealthChecker
                )
                if params.get('host_type') == 'remote':
                    checker = DM8RemoteHealthChecker(
                        db_dir=params['db_dir'],
                        ssh_host=params['ssh_host'],
                        ssh_port=int(params.get('ssh_port', 22)),
                        ssh_user=params.get('ssh_user', 'root'),
                        ssh_password=params.get('ssh_password', ''),
                        ssh_key_file=params.get('ssh_key_file', ''),
                        ssh_key_password=params.get('ssh_key_password', ''),
                        page_size=params.get('page_size', 0),
                    )
                else:
                    checker = DM8OfflineHealthChecker(
                        params['db_dir'], params.get('page_size', 0)
                    )

                result = checker.run()
                dm8_offline_tasks[tid]['status'] = 'done'
                dm8_offline_tasks[tid]['result'] = result
            except Exception as e:
                dm8_offline_tasks[tid]['status'] = 'error'
                dm8_offline_tasks[tid]['error'] = str(e)
                dm8_offline_tasks[tid]['traceback'] = traceback.format_exc()
            finally:
                if 'checker' in dir():
                    try:
                        checker.close()
                    except Exception:
                        pass

        check_params = {
            'db_dir': db_dir,
            'page_size': page_size,
            'host_type': host_type,
            'ssh_host': data.get('ssh_host', ''),
            'ssh_port': data.get('ssh_port', 22),
            'ssh_user': data.get('ssh_user', 'root'),
            'ssh_password': data.get('ssh_password', ''),
            'ssh_key_file': data.get('ssh_key_file', ''),
            'ssh_key_password': data.get('ssh_key_password', ''),
        }

        t = threading.Thread(target=_run_offline_check,
                             args=(task_id, check_params))
        t.daemon = True
        t.start()

        return jsonify({'ok': True, 'task_id': task_id})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/api/dm8_offline/status/<task_id>', methods=['GET'])
def api_dm8_offline_status(task_id):
    """查询 DM8 离线检查任务状态"""
    task = dm8_offline_tasks.get(task_id)
    if not task:
        return jsonify({'ok': False, 'msg': '任务不存在'})
    return jsonify({
        'ok': True,
        'status': task['status'],
        'result': task.get('result'),
        'error': task.get('error'),
    })


@app.route('/api/dm8_offline/report/<task_id>', methods=['GET'])
def api_dm8_offline_report(task_id):
    """获取 DM8 离线检查的 Word 报告（同时落盘到 reports 目录）"""
    task = dm8_offline_tasks.get(task_id)
    if not task or task['status'] != 'done':
        return jsonify({'ok': False, 'msg': '报告尚未就绪'})

    from modules.ingest.dm8_offline import generate_offline_report_word
    from flask import send_file

    result = task['result']
    mode = result.get('mode', 'local')

    # 生成文件名
    if mode == 'remote':
        ssh_host = result.get('ssh_host', 'remote')
        filename = f'DM8离线存储检查报告_SSH_{ssh_host}_{task_id[:8]}.docx'
    else:
        filename = f'DM8离线存储检查报告_本机_{task_id[:8]}.docx'

    # 落盘到 reports 目录（与其他巡检报告统一管理）
    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    ofile = os.path.join(reports_dir, filename)

    try:
        report_path = generate_offline_report_word(result, ofile)
        with open(report_path, 'rb') as f:
            file_data = f.read()
        return send_file(
            io.BytesIO(file_data),
            mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        return jsonify({'ok': False, 'msg': f'生成报告失败: {e}'})


# ─────────────────────────────────────────────────────────────────────────────
# JDBC 驱动管理 API（Stage A：仅注册表 + 上传/删除/激活，不改插件）
# ─────────────────────────────────────────────────────────────────────────────
# 单文件上传硬上限 200MB（多数 JDBC 驱动 jar ≤ 100MB）
MAX_DRIVER_UPLOAD_BYTES = 200 * 1024 * 1024

@app.route('/api/drivers/types', methods=['GET'])
def api_drivers_types():
    """返回 db_type 清单；?hidden=1 返回已隐藏类型（回收站）"""
    try:
        from modules import driver_registry as dr
        if request.args.get('hidden', '0') in ('1', 'true', 'yes'):
            types = dr.list_hidden_db_types()
        else:
            types = dr.list_db_types()
        # 统计每个类型的已上传驱动数
        result = []
        for t in types:
            drivers = dr.list_drivers(t['key'])
            t2 = dict(t)
            t2['driver_count'] = len(drivers)
            t2['active_version'] = next((d['version'] for d in drivers if d['is_active']), '')
            result.append(t2)
        return jsonify({'ok': True, 'types': result})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/types/<db_type>/delete', methods=['POST'])
def api_drivers_types_delete(db_type):
    """隐藏（删除）某个数据库类型，同时清理该类型下所有驱动"""
    try:
        # 仅管理员可删除数据库/产品类型
        if not session.get('is_admin', False):
            return jsonify({'ok': False, 'msg': '只有管理员才能删除数据库类型', 'error': 'permission_denied'}), 403
        from modules import driver_registry as dr
        ok, msg = dr.hide_db_type(db_type)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/types/<db_type>/restore', methods=['POST'])
def api_drivers_types_restore(db_type):
    """恢复之前隐藏的数据库类型"""
    try:
        from modules import driver_registry as dr
        ok, msg = dr.unhide_db_type(db_type)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/types', methods=['POST'])
def api_drivers_types_create():
    """新增一个用户自定义数据库类型"""
    try:
        from modules import driver_registry as dr
        data = request.get_json(force=True, silent=True) or {}
        key = (data.get('key') or '').strip()
        name_zh = (data.get('name_zh') or '').strip()
        name_en = (data.get('name_en') or '').strip()
        driver_class_hint = (data.get('driver_class_hint') or '').strip()
        is_jdbc = bool(data.get('is_jdbc', True))
        ok, msg = dr.add_custom_db_type(key, name_zh, name_en, driver_class_hint, is_jdbc)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/types/<db_type>/delete-custom', methods=['POST'])
def api_drivers_types_delete_custom(db_type):
    """真删用户自定义数据库类型（同时清理其下所有驱动）"""
    try:
        # 仅管理员可删除数据库/产品类型
        if not session.get('is_admin', False):
            return jsonify({'ok': False, 'msg': '只有管理员才能删除数据库类型', 'error': 'permission_denied'}), 403
        from modules import driver_registry as dr
        ok, msg = dr.delete_custom_db_type(db_type)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/list', methods=['GET'])
def api_drivers_list():
    """列出某 db_type 的所有已登记驱动"""
    try:
        from modules import driver_registry as dr
        db_type = request.args.get('db_type', '').strip()
        if not db_type:
            return jsonify({'ok': False, 'error': 'db_type 不能为空'})
        drivers = dr.list_drivers(db_type)
        return jsonify({'ok': True, 'drivers': drivers, 'db_type': db_type})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/upload', methods=['POST'])
def api_drivers_upload():
    """
    上传新的 JDBC 驱动 jar
    表单字段: file (jar), db_type, version, driver_class (可选，自动用 hint 兜底), note (可选)
    """
    try:
        from modules import driver_registry as dr
        if 'file' not in request.files:
            return jsonify({'ok': False, 'error': '未收到文件'})
        f = request.files['file']
        # Flask 的 f.filename 是 Content-Disposition 里的原始文件名；curl 没传时
        # 会给临时名（如 tmp.XXXX.jar）。若文件名不像 jar，回退到占位名。
        orig_name = (f.filename or '').strip()
        if not orig_name or not orig_name.lower().endswith('.jar'):
            # 用 db_type + version 推断默认名
            from modules import driver_registry as dr
            hint = next((t['driver_class_hint'] for t in dr.list_db_types() if t['key'] == db_type), db_type or 'driver')
            # 从 hint 推导：com.mysql.cj.jdbc.Driver → mysql
            vendor = db_type or 'driver'
            version_safe = re.sub(r'[^A-Za-z0-9._\-+]', '_', version) if version else '1.0'
            orig_name = f'{vendor}-{version_safe}.jar'
            print(f'[driver_upload] 使用兜底文件名: {orig_name}')
        if not orig_name:
            return jsonify({'ok': False, 'error': '文件名为空'})

        # 立即校验 Content-Length，防超大上传
        cl = request.content_length or 0
        if cl > MAX_DRIVER_UPLOAD_BYTES:
            return jsonify({'ok': False, 'error': f'文件过大（>{MAX_DRIVER_UPLOAD_BYTES // 1024 // 1024}MB）'})

        db_type = (request.form.get('db_type') or '').strip()
        version = (request.form.get('version') or '').strip()
        driver_class = (request.form.get('driver_class') or '').strip()
        note = (request.form.get('note') or '').strip()

        # driver_class 为空时用 catalog 提示兜底
        if not driver_class:
            hint = next((t['driver_class_hint'] for t in dr.list_db_types() if t['key'] == db_type), '')
            driver_class = hint

        # 保存到临时文件后传给 driver_registry.add_driver
        import tempfile, os
        suffix = os.path.splitext(orig_name)[1] or '.jar'
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        f.save(tmp.name)
        tmp.close()

        ok, msg, new_id = dr.add_driver(
            db_type=db_type, version=version, driver_class=driver_class,
            src_path=tmp.name, original_filename=orig_name, note=note
        )
        # 清理临时文件（add_driver 成功后已移走）
        try:
            if os.path.exists(tmp.name):
                os.remove(tmp.name)
        except Exception:
            pass

        if not ok:
            return jsonify({'ok': False, 'error': msg})
        return jsonify({'ok': True, 'msg': msg, 'id': new_id})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/<int:driver_id>/delete', methods=['POST'])
def api_drivers_delete(driver_id):
    """删除驱动（同时移走 jar 文件）"""
    try:
        from modules import driver_registry as dr
        ok, msg = dr.delete_driver(driver_id)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/drivers/<int:driver_id>/activate', methods=['POST'])
def api_drivers_activate(driver_id):
    """设为该 db_type 的默认驱动"""
    try:
        from modules import driver_registry as dr
        ok, msg = dr.activate_driver(driver_id)
        return jsonify({'ok': ok, 'msg': msg})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)[:200]})


@app.route('/api/system/shutdown', methods=['POST'])
def api_system_shutdown():
    """本机强制退出（Git Bash/伪终端下 Ctrl+C 无效时的兜底通道）。

    背景：mintty/MSYS2 伪终端里 Ctrl+C 的模拟信号无法投递到原生 Windows
    Python，且无真实控制台事件——五层信号防线全部落空。此接口供本机
    手动触发退出：`curl -X POST http://127.0.0.1:5003/api/system/shutdown
    -H "X-Admin-Token: <启动时打印的管理令牌>"`。

    安全：仅允许本机回环来源 + X-Admin-Token 校验（随机 64 hex，启动时
    打印在控制台），局域网内无法调用。
    """
    try:
        from modules.web.api import _ADMIN_TOKEN
        _ra = (request.remote_addr or '')
        if _ra not in ('127.0.0.1', '::1'):
            return jsonify({'ok': False, 'error': '仅允许本机调用'}), 403
        if request.headers.get('X-Admin-Token', '') != _ADMIN_TOKEN:
            return jsonify({'ok': False, 'error': '管理令牌无效'}), 403
    except Exception:  # noqa: BLE001
        return jsonify({'ok': False, 'error': '校验失败'}), 500
    # 先回 200 再强杀：daemon 线程 os._exit(0) 不阻塞也不等待
    _shutdown_threading.Thread(target=_request_shutdown, daemon=True).start()
    return jsonify({'ok': True, 'msg': '正在退出...'})


def main():
    # ── 信号处理：确保 Ctrl+C / 关闭窗口 / SIGTERM 都能立即退出 ──
    # 设计要点（修复 gevent 模式 Ctrl+C 失效）：
    #   - gevent 的信号 watcher 必须挂在「运行 hub 的线程（主线程）」。把 server 放到
    #     子线程会让 hub 在子线程，导致 gevent.signal_handler 注册被 ValueError 吞掉、
    #     主线程的 signal.signal 重注册因无 hub 也无效——这正是之前「运行一阵后停不了」的根因。
    #   - 因此 server 直接在【主线程】运行，gevent hub 在主线程，所有信号机制才有效。
    #   - Windows 控制台处理器（OS 层）绕开一切 Python/gevent 接管，作为最可靠必杀。

    # ── 启动 Banner：必须是第一段控制台输出（早于下方插件加载日志）──
    _print_startup_banner()

    # ── 中央日志中枢：汇聚各子系统带分类标签的日志，供「运行日志」页过滤 ──
    # 必须在监控线程 / 巡检任务启动前安装，确保捕获全量日志；幂等。
    try:
        from modules.loghub import init_loghub
        init_loghub()
    except Exception as _e:
        print(f"[startup] 初始化日志中枢失败（降级继续）: {_e}")

    _setup_driver_paths()
    # ── 初始化插件系统 ──
    # 主加载器切换为 plugin_core.load_plugins()（双类型支持）：
    # 规则插件按 entry 载 __init__.py 并 register() 注册进 PluginRegistry；
    # 巡检插件保持原路径。仅加载 enabled 目录，避免把 available 中的未启用插件注册进来。
    try:
        from modules.pluginkit.core import load_plugins
        _enabled_dir = os.path.join(
            str(PROJECT_ROOT), 'plugins', 'enabled'
        )
        loaded_count = load_plugins(_enabled_dir)
        if loaded_count:
            print(f"[插件] 已加载 {loaded_count} 个插件（规则插件经 PluginRegistry 注册）")
    except Exception as e:
        print(f"[插件] 初始化跳过: {e}")

    # 启动时为已启用插件补齐模板/基线数据（打包发布后 data/ 为空库时必需）
    try:
        from modules.pluginkit.loader import seed_enabled_plugins_data
        seeded = seed_enabled_plugins_data(_enabled_dir)
        if seeded:
            print(f"[插件] 已补齐 {seeded} 个插件的模板/基线数据")
    except Exception as e:
        print(f"[插件] 模板/基线种子数据初始化跳过: {e}")

    # 驱动管理登记种子导入（打包分发后 drivers.db 为空库时，从随包
    # modules/config/drivers_seed.json 恢复用户打包前的驱动登记；幂等）。
    # 随后再扫描 drivers/ 目录自动登记：Docker/exe 分发时种子 JSON 未必随包
    # （本地生成、被 git 忽略），只要 jar 在，驱动管理页面即可开箱即用。
    try:
        from modules.driver_registry import seed_driver_registry, scan_driver_dirs
        _seeded_drivers = seed_driver_registry()
        if _seeded_drivers:
            print(f"[驱动] 已从随包种子导入 {_seeded_drivers} 条驱动登记")
        _scanned_drivers = scan_driver_dirs()
        if _scanned_drivers:
            print(f"[驱动] 已扫描 drivers/ 目录自动登记 {_scanned_drivers} 条驱动")
    except Exception as e:
        print(f"[驱动] 驱动登记种子导入跳过: {e}")

    # DocKB 官方文档知识库策展种子自动播种（幂等：仅追加缺失事实，
    # 不清空/覆盖用户数据）。data/doc_kb.db 不随包分发，Docker/exe 首次
    # 启动若不播种则 AI 诊断的官方事实召回为空。
    try:
        from modules.doc_kb.models import seed_from_json as seed_doc_kb
        _doc_kb_seeded = seed_doc_kb()
        if _doc_kb_seeded:
            print(f"[DocKB] 已自动播种官方文档知识库 {_doc_kb_seeded} 条事实")
    except Exception as e:
        print(f"[DocKB] 官方文档知识库种子播种跳过: {e}")

    # 确保巡检配置库存在：data/ 是运行时目录（不随包发布），打包后首次启动
    # 时 inspection.db 并不存在，需在此建库建表并写入预设模板/阈值/基线，
    # 否则「巡检配置管理」相关接口会报 "unable to open database file"。
    try:
        from modules.inspection.dal import init_database as _init_inspection_db
        _init_inspection_db()
    except Exception as _e:
        print(f"[startup] 初始化 inspection.db 失败（降级继续）: {_e}")

    _verify_agreement_integrity()

    # 端口唯一来源：paths.service_port()（升级 worker 健康检查复用同一函数）
    port = paths.service_port()
    print(_t('webui.startup_msg').format(port=port))
    print("[提示] 按 Ctrl+C 停止服务\n")
    # Git Bash (mintty/MSYS2) 伪终端：Ctrl+C 的 MSYS2 模拟信号无法投递到原生
    # Windows Python，且没有真实控制台事件 → 五层信号处理全部落空。提前告知
    # 用户可用方案，避免「按 Ctrl+C 结束不掉进程」的困惑。
    if os.environ.get('MSYSTEM') and not getattr(sys, 'frozen', False):
        print("[提示] 当前运行在 Git Bash/MSYS2 伪终端下，Ctrl+C 可能无法结束本进程（mintty 信号无法投递到原生 Windows Python）。")
        print("       可选退出方式：")
        print("         ① 改用 PowerShell 或 cmd 启动（Ctrl+C 直接生效）；")
        print("         ② Git Bash 下用 `winpty python web_ui.py` 启动；")
        print("         ③ 本机触发退出：curl -X POST http://127.0.0.1:5003/api/system/shutdown -H \"X-Admin-Token: <上面的管理令牌>\"")
        print("         ④ 强杀：taskkill /F /PID <pid>（tasklist | findstr python 查 pid）\n")

    # 1) Windows 控制台级处理器（OS 层，cmd/PowerShell 关闭窗口/Ctrl+C 必杀，
    #    gevent 吞不掉、PyInstaller 同样有效）+ 持续保活确保永远抢在最前
    _register_console_ctrl_handler()
    _start_ctrl_keepalive()

    # 2) 标准 Python 信号（非 gevent 模式下主线程注册即生效）
    _install_python_signals()

    # 2.5) Git Bash / MSYS2 伪终端兜底：那里没有真实 Windows 控制台事件，
    #      第 1 步的 SetConsoleCtrlHandler 永不触发、SIGINT 也投递不到原生进程，
    #      只能靠直接读 stdin 的 Ctrl+C 原始字符（0x03）与 EOF 来强杀。
    _start_stdin_watchdog()

    # 3) gevent 模式：必须在【主线程】用 gevent.signal_handler 注册，因为它的信号 watcher
    #    挂在当前线程（主线程）的 hub 上。server 即将在主线程运行，hub 会在此线程启动，
    #    此处注册即可成为 SIGINT/SIGTERM 的权威退出入口（直接 os._exit(0)）。
    #    注意：gevent.signal_handler 调用时会传 (sig, frame)，故 _request_shutdown 已兼容该签名。
    if _socketio_async_mode == 'gevent':
        try:
            gevent.signal_handler(signal.SIGINT, _request_shutdown)
            gevent.signal_handler(signal.SIGTERM, _request_shutdown)
            if platform.system().lower() == 'windows':
                gevent.signal_handler(signal.SIGBREAK, _request_shutdown)
        except Exception:
            pass

        # 3.5) hub 起来后周期性抢回 Python 层信号处理器，防止运行期被 gevent/
        #      flask-socketio 改写导致「刚启动能停、跑一阵停不了」。
        _start_signal_rearm()

    # 4) 主线程运行 server（gevent hub 在此线程），Ctrl+C 由 1~3.5 接管 → os._exit(0)
    # 开发模式：通过环境变量 FLASK_DEBUG=1 启用调试（详细错误页/调试器）。
    # 【重要】gevent/eventlet 模式下 debug=True 会让 flask_socketio 自动把
    # use_reloader 置 True，内部走 werkzeug.run_with_reloader：额外拉起一个子进程、
    # 把 server 塞进 daemon 线程——与「server 必须跑在主线程（gevent hub/信号）」
    # 及 dev.py 监督器的进程模型冲突，造成整份应用被初始化两遍、启动即 EIO/退出。
    # 故这两种模式必须显式关掉 reloader（源码热重载由 dev.py 监督器负责）；
    # 仅 threading 模式保留 werkzeug 原生 reloader（dev.py 在该模式 exec 转交）。
    debug_mode = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes')
    if debug_mode:
        print("[开发模式] 调试已启用（gevent 下热重载由 dev.py 监督器负责）")
    _use_reloader = debug_mode and _socketio_async_mode == 'threading'
    try:
        # 监听地址可用环境变量 DBCHECK_HOST 覆盖（默认 0.0.0.0，保持原有行为不变）；
        # 隔离测试场景可设为 127.0.0.1，避免测试实例占用对外网卡地址
        _bind_host = os.environ.get('DBCHECK_HOST', '').strip() or '0.0.0.0'
        socketio.run(
            app,
            host=_bind_host,
            port=port,
            debug=debug_mode,
            use_reloader=_use_reloader,
            allow_unsafe_werkzeug=True,
        )
    except KeyboardInterrupt:
        _request_shutdown()
    except BaseException as _e:  # 含 SystemExit/GreenletExit：一律强杀，绝不留残进程
        try:
            print(f"[主程序] server 退出: {type(_e).__name__}: {_e}")
        except Exception:
            pass
    _request_shutdown()


if __name__ == '__main__':
    main()
