# coding: utf-8
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck 通知模块
================
支持邮件（SMTP）和 Webhook（企业微信/钉钉/自定义）通知

配置说明：
- 邮件配置读取 dbc_config.json 中的 notification.email 字段
- Webhook 配置读取 dbc_config.json 中的 notification.webhook 字段
- 也支持从 .env 文件读取（优先级更高）

.env 配置示例：
    SMTP_HOST=smtp.qq.com
    SMTP_PORT=587
    SMTP_USER=your_email@qq.com
    SMTP_PASSWORD=your授权码
    SMTP_USE_TLS=true
    SMTP_FROM_NAME=DBCheck巡检报告

Webhook 代理与 SSL 配置说明：
- Webhook 配置读取 dbc_config.json 中的 notification.webhook 字段
- 内网环境无法直连企业微信/钉钉 API 时，可在 notification.webhook.proxy
  配置 HTTP/HTTPS 代理地址，格式：http://[user:pass@]host:port
- 若代理做了 SSL 解密（HTTPS 中间人），会出现
  CERTIFICATE_VERIFY_FAILED，此时二选一：
    1) 在 notification.webhook.ca_cert 指定代理根证书路径（推荐，安全）
    2) 在 notification.webhook.verify_ssl 设为 false 跳过证书校验（不推荐）
- 也可通过 .env 覆盖（优先级更高）：
    WEBHOOK_PROXY=http://192.168.1.10:8080
    WEBHOOK_CA_CERT=/etc/ssl/certs/corp-ca.pem
    WEBHOOK_VERIFY_SSL=false
"""
from modules.core.paths import PROJECT_ROOT, DBC_CONFIG_PATH
import os, ssl, smtplib, json, datetime, mimetypes, time, threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from urllib.request import urlopen, Request, build_opener, ProxyHandler, HTTPSHandler
from urllib.error import URLError, HTTPError

# 加密支持
try:
    from cryptography.fernet import Fernet
    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False

SCRIPT_DIR = str(PROJECT_ROOT)
CONFIG_FILE = str(DBC_CONFIG_PATH)
ENCRYPTION_KEY_NAME = 'notification_encryption_key'


# SMTP 发送串行锁：多数 SMTP 服务限制同一账号的并发会话数，
# 多个告警线程同时发信会被拒一条（表现为「多个告警只收到一封邮件」）
_SMTP_SEND_LOCK = threading.Lock()


def _read_config_file():
    """读取 dbc_config.json；瞬时损坏（并发写半截）重试一次，持续损坏返回 None。

    返回 None 表示「不要写」——否则会以 {} 为基底整体覆盖，清空其他配置节点。
    """
    for attempt in (1, 2):
        if not os.path.exists(CONFIG_FILE):
            return {}
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            if attempt == 1:
                time.sleep(0.05)
    return None


def _atomic_write_json(path, data):
    """原子写 JSON：先写临时文件再 os.replace，避免并发读到半截文件。"""
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _get_fernet(create=True):
    """获取 Fernet 加密密钥（保存在 dbc_config.json 的 notification 节点）。

    create=False（解密路径）时绝不生成/写文件——否则密钥缺失或配置瞬时
    不可读时会轮换密钥，导致已存密文永久无法解密。
    """
    if not HAS_CRYPTOGRAPHY:
        return None
    config = _read_config_file()
    if config is None:
        # 配置文件持续不可读：中止，绝不整体覆盖（会把其他配置节点全部清空）
        print('dbc_config.json 读取失败，已跳过加密密钥操作以避免破坏配置')
        return None
    key_b64 = (config.get('notification') or {}).get(ENCRYPTION_KEY_NAME)
    if key_b64:
        return Fernet(key_b64.encode('utf-8'))
    if not create:
        return None
    key = Fernet.generate_key()
    key_b64 = key.decode('utf-8')
    if 'notification' not in config:
        config['notification'] = {}
    config['notification'][ENCRYPTION_KEY_NAME] = key_b64
    try:
        _atomic_write_json(CONFIG_FILE, config)
    except Exception as e:
        print('保存加密密钥失败: %s' % e)
    return Fernet(key)


# 解密失败只提示一次（每轮采样都会调 _load_config，避免刷屏）
_decrypt_fail_logged = [False]


def _encrypt_password(password):
    """加密密码用于存储"""
    if not password:
        return ''
    if not HAS_CRYPTOGRAPHY:
        import base64
        return '_b64_' + base64.b64encode(password.encode('utf-8')).decode('utf-8')
    fernet = _get_fernet()
    if fernet is None:
        import base64
        return '_b64_' + base64.b64encode(password.encode('utf-8')).decode('utf-8')
    return '_enc_' + fernet.encrypt(password.encode('utf-8')).decode('utf-8')


def _decrypt_password(encrypted):
    """解密存储的密码"""
    if not encrypted:
        return ''
    if encrypted.startswith('_enc_'):
        if not HAS_CRYPTOGRAPHY:
            print('cryptography 库未安装，无法解密密码')
            return ''
        fernet = _get_fernet(create=False)
        if fernet is None:
            print('获取加密密钥失败，无法解密密码')
            return ''
        try:
            pwd = fernet.decrypt(encrypted[5:].encode('utf-8')).decode('utf-8')
            _decrypt_fail_logged[0] = False  # 解密成功，重新武装失败提示
            return pwd
        except Exception as e:
            # InvalidToken 的 str() 为空串，故给出可操作的说明；只提示一次防刷屏
            if not _decrypt_fail_logged[0]:
                _decrypt_fail_logged[0] = True
                print('解密邮件密码失败: %s —— 密文与当前加密密钥不匹配'
                      '（密钥曾被重置或配置文件曾被异常重建）。'
                      '请在 Web 设置页重新填写并保存邮箱密码以恢复邮件通知。' % e)
            return ''
    elif encrypted.startswith('_b64_'):
        import base64
        try:
            return base64.b64decode(encrypted[5:].encode('utf-8')).decode('utf-8')
        except Exception as e:
            print('Base64 解码密码失败: %s' % e)
            return ''
    else:
        return encrypted


def _normalize_proxy(proxy):
    """规范化代理地址：去除空白，缺少协议时默认补 http://"""
    if not proxy:
        return ''
    proxy = str(proxy).strip()
    if not proxy:
        return ''
    if '://' not in proxy:
        proxy = 'http://' + proxy
    return proxy


def _build_ssl_context(verify_ssl=True, ca_cert=''):
    """构建 SSL 上下文。

    - 指定 ca_cert 时使用该 CA 证书包校验（推荐，适用于代理 SSL 解密场景）
    - verify_ssl=False 时跳过证书校验（不安全，仅内网临时排障使用）
    - 默认返回 None，表示使用系统默认校验，行为不变
    """
    if ca_cert:
        ca_cert = str(ca_cert).strip()
        if ca_cert and os.path.isfile(ca_cert):
            return ssl.create_default_context(cafile=ca_cert)
        print('Webhook CA 证书文件不存在，已回退默认校验: %s' % ca_cert)
    if not verify_ssl:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return None


def _build_webhook_opener(proxy='', verify_ssl=True, ca_cert=''):
    """根据代理与 SSL 配置构建 urllib opener。

    - 代理与 SSL 均为默认配置时返回 None（调用方使用默认全局 opener，行为不变）
    - 支持 http:// 与 https:// 代理；代理认证写在 URL 中，
      例如 http://user:pass@192.168.1.10:8080
    - 不支持的协议（如 socks5）会打印提示并回退为直连
    - ca_cert 指定 CA 证书包，verify_ssl=False 跳过校验（应对代理 SSL 解密）
    """
    proxy = _normalize_proxy(proxy)
    handlers = []
    if proxy:
        if proxy.startswith('http://') or proxy.startswith('https://'):
            handlers.append(ProxyHandler({'http': proxy, 'https': proxy}))
        else:
            print('Webhook 代理协议不支持（仅支持 http/https）: %s' % proxy)
    ctx = _build_ssl_context(verify_ssl, ca_cert)
    if ctx is not None:
        handlers.append(HTTPSHandler(context=ctx))
    if not handlers:
        return None
    return build_opener(*handlers)


def _load_config():
    """加载通知配置（从 dbc_config.json notification 节点，支持 .env 覆盖）"""
    cfg = {}

    # 从 dbc_config.json 的 notification 节点读取
    config = _read_config_file()
    if config:
        cfg = config.get('notification', {}) or {}

    # 从旧 notifier_config.json 迁移（存在则合并后删除）
    old_path = os.path.join(SCRIPT_DIR, 'notifier_config.json')
    if os.path.exists(old_path):
        try:
            with open(old_path, 'r', encoding='utf-8') as f:
                old_cfg = json.load(f)
            if 'email' in old_cfg:
                cfg.setdefault('email', {}).update(old_cfg['email'])
            if 'webhook' in old_cfg:
                cfg.setdefault('webhook', {}).update(old_cfg['webhook'])
            _save_config(cfg)
            os.remove(old_path)
            print('已迁移 notifier_config.json 到 dbc_config.json')
        except Exception as e:
            print('迁移 notifier_config.json 失败: %s' % e)

    # .env 覆盖（最高优先级）
    env_file = os.path.join(SCRIPT_DIR, '.env')
    if os.path.exists(env_file):
        try:
            with open(env_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' in line:
                        k, v = line.split('=', 1)
                        os.environ[k.strip()] = v.strip()
        except Exception:
            pass

    if 'SMTP_HOST' in os.environ:
        cfg.setdefault('email', {})['host'] = os.environ['SMTP_HOST']
    if 'SMTP_PORT' in os.environ:
        cfg.setdefault('email', {})['port'] = int(os.environ['SMTP_PORT'])
    if 'SMTP_USER' in os.environ:
        cfg.setdefault('email', {})['user'] = os.environ['SMTP_USER']
    if 'SMTP_PASSWORD' in os.environ:
        cfg.setdefault('email', {})['password'] = os.environ['SMTP_PASSWORD']
    if 'SMTP_USE_TLS' in os.environ:
        cfg.setdefault('email', {})['use_tls'] = os.environ['SMTP_USE_TLS'].lower() in ('true', '1', 'yes')
    if 'SMTP_FROM_NAME' in os.environ:
        cfg.setdefault('email', {})['from_name'] = os.environ['SMTP_FROM_NAME']
    if 'WEBHOOK_URL' in os.environ:
        cfg.setdefault('webhook', {})['url'] = os.environ['WEBHOOK_URL']
    if 'WEBHOOK_TYPE' in os.environ:
        cfg.setdefault('webhook', {})['type'] = os.environ['WEBHOOK_TYPE']
    if 'WEBHOOK_PROXY' in os.environ:
        cfg.setdefault('webhook', {})['proxy'] = os.environ['WEBHOOK_PROXY']
    if 'WEBHOOK_CA_CERT' in os.environ:
        cfg.setdefault('webhook', {})['ca_cert'] = os.environ['WEBHOOK_CA_CERT']
    if 'WEBHOOK_VERIFY_SSL' in os.environ:
        cfg.setdefault('webhook', {})['verify_ssl'] = os.environ['WEBHOOK_VERIFY_SSL'].lower() in ('true', '1', 'yes')
    if 'REPORT_BASE_URL' in os.environ:
        cfg['report_base_url'] = os.environ['REPORT_BASE_URL']

    # 解密密码
    if 'email' in cfg and 'password' in cfg['email']:
        try:
            cfg['email']['password'] = _decrypt_password(cfg['email']['password'])
        except Exception as e:
            print('解密邮件密码失败: %s' % e)
            cfg['email']['password'] = ''

    return cfg


def _save_config(cfg):
    """保存通知配置到 dbc_config.json（只更新 notification 节点，保留其他配置）"""
    try:
        save_cfg = json.loads(json.dumps(cfg))

        # 先加密（首次会生成并持久化加密密钥），再读基底配置，
        # 否则本次读到的旧快照会把 _get_fernet 刚写入的密钥冲掉
        if 'email' in save_cfg and 'password' in save_cfg['email']:
            save_cfg['email']['password'] = _encrypt_password(save_cfg['email']['password'])
            # 密码重新加密成功后，重置解密失败提示标记（下次失败允许再提示一次）
            _decrypt_fail_logged[0] = False

        config = _read_config_file()
        if config is None:
            # 配置文件持续不可读：中止保存，避免以空配置为基底整体覆盖
            print('dbc_config.json 读取失败，已放弃保存通知配置以避免破坏其他配置节点')
            return False

        # notification 节点是整体替换，必须显式保留已持久化的加密密钥，
        # 否则首次保存密码时刚生成的密钥会被冲掉，密文从此永久无法解密
        existing_key = (config.get('notification') or {}).get(ENCRYPTION_KEY_NAME)
        if existing_key:
            save_cfg[ENCRYPTION_KEY_NAME] = existing_key

        config['notification'] = save_cfg

        _atomic_write_json(CONFIG_FILE, config)
        return True
    except Exception as e:
        print('保存通知配置失败: %s' % e)
        return False


def is_loopback_url(url):
    """判断 URL 的主机是否为回环 / 不可外部访问地址。

    用于避免把 ``http://localhost:5003`` 这类地址写进通知邮件的报告链接：
    收件人在其它电脑上打开会指向收件人自己的机器，链接必然打不开。
    """
    if not url:
        return False
    try:
        from urllib.parse import urlparse
        raw = str(url).strip()
        # 没有 scheme 时 urlparse 会把 'localhost:5003' 误当成 scheme，先补全
        if '://' not in raw:
            raw = 'http://' + raw
        host = (urlparse(raw).hostname or '').lower().strip('[]')
    except Exception:
        return False
    if not host:
        return False
    if host in ('localhost', 'localhost.localdomain', '::1', '::', '0.0.0.0',
                '0:0:0:0:0:0:0:1', '0:0:0:0:0:0:0:0'):
        return True
    if host.startswith('127.'):
        return True
    return False


def get_report_base_url(cfg=None, port=None):
    """返回巡检报告查看链接的基址（不带结尾 '/'）。

    优先使用 notification.report_base_url（可由 .env 的 REPORT_BASE_URL 覆盖）；
    未配置时自动探测本机出口 IP，端口取 ``port``（缺省为 Web 服务默认 5003）；
    探测失败返回空字符串（调用方据此决定是否展示链接）。
    """
    if cfg is None:
        try:
            cfg = _load_config()
        except Exception:
            cfg = {}
    base = ''
    if isinstance(cfg, dict):
        base = str(cfg.get('report_base_url') or '').strip()
    if base:
        return base.rstrip('/')

    # 自动探测本机可达 IP（UDP connect 不实际发包，仅用于选出网卡地址）
    candidates = []
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(('8.8.8.8', 80))
            candidates.append(s.getsockname()[0])
        finally:
            s.close()
    except Exception:
        pass
    try:
        import socket
        candidates.append(socket.gethostbyname(socket.gethostname()))
    except Exception:
        pass
    try:
        web_port = int(port) if port else 5003
    except (TypeError, ValueError):
        web_port = 5003
    for ip in candidates:
        if not ip:
            continue
        candidate = 'http://%s:%d' % (ip, web_port)
        if not is_loopback_url(candidate):
            return candidate
    return ''


def resolve_report_base_url(cfg=None, remembered_base_url=''):
    """确定通知中报告链接的基址（不带结尾 '/'）——单一事实来源。

    优先级：
    1) 显式配置 ``notification.report_base_url``（或环境变量 ``REPORT_BASE_URL``）。
       管理员最清楚外部可访问地址，尊重其选择，即使填的是 localhost 也不擅自改写。
    2) 浏览器最近访问 Web UI 的地址（``remembered_base_url``），但**回环地址一律丢弃**：
       管理员在服务器本机用 localhost 打开一次，不应污染后续所有通知链接。
    3) 自动探测本机出口 LAN IP + Web 服务端口（``get_report_base_url``）。
       回环地址虽不能作为基址，但其端口是真实监听端口，会被提取给自动探测使用，
       避免服务跑在 8080 等自定义端口时探测结果仍写死 5003。

    Web 路由与后台调度器都调用本函数，避免各自维护一套判定逻辑。
    """
    if cfg is None:
        try:
            cfg = _load_config()
        except Exception:
            cfg = {}
    base = ''
    if isinstance(cfg, dict):
        base = str(cfg.get('report_base_url') or '').strip().rstrip('/')
    if not base and remembered_base_url:
        candidate = str(remembered_base_url).strip().rstrip('/')
        if candidate and not is_loopback_url(candidate):
            base = candidate
    if not base:
        port_hint = None
        if remembered_base_url:
            try:
                from urllib.parse import urlparse
                raw = str(remembered_base_url).strip()
                if '://' not in raw:
                    raw = 'http://' + raw
                port_hint = urlparse(raw).port
            except Exception:
                port_hint = None
        base = get_report_base_url(cfg, port=port_hint)
    return base


def build_share_url(base_url, share_id):
    """拼接分享报告链接：<base_url>/share/<share_id>"""
    if not base_url or not share_id:
        return ''
    return '%s/share/%s' % (str(base_url).rstrip('/'), share_id)


# ── 邮件通知 ────────────────────────────────────────────────

class EmailNotifier:
    """邮件通知器"""

    def __init__(self, cfg=None):
        if cfg is None:
            cfg = _load_config().get('email', {})
        self.host = cfg.get('host', '')
        self.port = int(cfg.get('port', 587))
        self.user = cfg.get('user', '')
        self.password = cfg.get('password', '')
        self.use_tls = cfg.get('use_tls', True)
        self.from_name = cfg.get('from_name', 'DBCheck 巡检报告')
        self.recipients = cfg.get('recipients', [])

    def send_report(self, label, db_type, report_file, recipients=None, custom_msg=None,
                    issue_count=None, report_url=None):
        if not recipients:
            recipients = self.recipients or []
        if not recipients:
            raise ValueError('没有指定收件人')

        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        if custom_msg:
            body = custom_msg
        else:
            rows = [('数据库', label), ('类型', db_type)]
            if issue_count is not None:
                rows.append(('问题数', str(issue_count)))
            rows.append(('生成时间', now))
            trs = ''.join(
                '<tr><td style="padding:8px;border:1px solid #ddd;"><b>%s</b></td>'
                '<td style="padding:8px;border:1px solid #ddd;">%s</td></tr>' % (k, v)
                for k, v in rows
            )
            link = ('<p style="margin-top:16px;"><a href="%s">查看在线巡检报告</a></p>' % report_url) if report_url else ''
            body = (
                '<h2>DBCheck 定时巡检报告</h2>'
                '<table style="border-collapse:collapse; font-family:Arial,sans-serif;">%s</table>'
                '<p style="margin-top:20px;">详见附件报告。</p>%s'
            ) % (trs, link)

        msg = MIMEMultipart('mixed')
        msg['From'] = self.user
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = '[DBCheck] %s - %s 巡检报告 %s' % (
            label, db_type, now[:10])

        html_part = MIMEText(body, 'html', 'utf-8')
        msg.attach(html_part)

        if report_file and os.path.exists(report_file):
            with open(report_file, 'rb') as f:
                part = MIMEBase('application', 'octet-stream')
                part.set_payload(f.read())
                encoders.encode_base64(part)
                filename = os.path.basename(report_file)
                from email.header import Header
                filename_encoded = str(Header(filename, 'utf-8'))
                part.add_header('Content-Disposition', 'attachment',
                               filename=filename_encoded)
                msg.attach(part)

        return self._send_smtp(msg, recipients)

    def send_alert_mail(self, subject, html_body, recipients=None):
        """发送告警邮件（HTML 正文、无附件），返回 (ok, error_msg)。

        与 send_report（巡检报告带附件）区分：告警通知追求轻量即时。
        """
        if not recipients:
            recipients = self.recipients or []
        if not recipients:
            return False, '没有指定收件人'
        msg = MIMEMultipart('alternative')
        msg['From'] = self.user
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = subject
        msg.attach(MIMEText(html_body, 'html', 'utf-8'))
        return self._send_smtp(msg, recipients)

    def send_test(self, recipients=None):
        """发送测试邮件（无附件，纯通知），返回 (ok, error_msg)"""
        if not recipients:
            recipients = self.recipients or []
        if not recipients:
            return False, '没有指定收件人'

        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        body = (
            '<h2>DBCheck 邮件通知测试</h2>'
            '<p>这是一封测试邮件，收到说明您的邮件通知配置正确。</p>'
            '<hr>'
            '<p style="color:#888;font-size:12px">发送时间：%s</p>'
            '<p style="color:#888;font-size:12px">发件人：%s</p>'
        ) % (now, self.from_name or self.user)

        msg = MIMEMultipart('mixed')
        msg['From'] = self.user
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = '[DBCheck] 邮件通知测试 %s' % now[:10]

        html_part = MIMEText(body, 'html', 'utf-8')
        msg.attach(html_part)

        return self._send_smtp(msg, recipients)

    def _send_smtp(self, msg, recipients):
        # 串行发送：避免同账号并发 SMTP 会话被服务端限制拒绝
        with _SMTP_SEND_LOCK:
            return self._send_smtp_locked(msg, recipients)

    def _send_smtp_locked(self, msg, recipients):
        try:
            if self.port == 465:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=30)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=30)
                if self.use_tls:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
            server.login(self.user, self.password)
            server.sendmail(self.user, recipients, msg.as_string())
            server.quit()
            print('邮件发送成功: %s' % ', '.join(recipients))
            return True, None
        except smtplib.SMTPAuthenticationError as e:
            msg = 'SMTP 认证失败，请检查用户名和密码/授权码: %s' % e
            print('邮件发送失败: %s' % msg)
            return False, msg
        except smtplib.SMTPException as e:
            msg = 'SMTP 错误: %s' % e
            print('邮件发送失败: %s' % msg)
            return False, msg
        except Exception as e:
            msg = '邮件发送异常: %s' % e
            print(msg)
            return False, msg

    def test_connection(self):
        try:
            if self.port == 465:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=10)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=10)
                if self.use_tls:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
            server.login(self.user, self.password)
            server.quit()
            return True, 'SMTP 连接成功'
        except Exception as e:
            return False, str(e)


# ── Webhook 通知 ─────────────────────────────────────────────

class WebhookNotifier:
    """Webhook 通知器（支持企业微信、钉钉、自定义 Webhook）"""

    def __init__(self, cfg=None):
        if cfg is None:
            cfg = _load_config().get('webhook', {})
        self.url = cfg.get('url', '')
        self.wtype = cfg.get('type', 'custom')
        self.secret = cfg.get('secret', '')
        self.at_mobiles = cfg.get('at_mobiles', [])
        self.is_at_all = cfg.get('is_at_all', False)
        # 网络代理（内网无法直连企业微信/钉钉 API 时使用）
        self.proxy = cfg.get('proxy', '')
        # SSL 证书校验：ca_cert 指定代理根证书，verify_ssl=False 跳过校验
        self.verify_ssl = cfg.get('verify_ssl', True)
        self.ca_cert = cfg.get('ca_cert', '')

    def send_alert(self, label, db_type, status, error=None, report_file=None,
                   issue_count=None, report_url=None):
        if not self.url:
            raise ValueError('Webhook URL 未配置')
        if self.wtype == 'wecom':
            payload = self._build_wecom_payload(label, db_type, status, error, issue_count, report_url)
        elif self.wtype == 'dingtalk':
            payload = self._build_dingtalk_payload(label, db_type, status, error, issue_count, report_url)
        else:
            payload = self._build_custom_payload(label, db_type, status, error, issue_count, report_url)
        return self._send_webhook(payload)

    def _build_wecom_payload(self, label, db_type, status, error, issue_count=None, report_url=None):
        content = [
            'DBCheck 定时巡检通知',
            '━━━━━━━━━━━━━━━━━',
            '数据库: %s' % label,
            '类型: %s' % db_type,
            '状态: %s' % status,
        ]
        if issue_count is not None:
            content.append('问题数: %s' % issue_count)
        content.append('时间: %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        if error:
            content.append('错误: %s' % error[:200])
        if report_url:
            content.append('[查看巡检简报](%s)' % report_url)
        return {
            'msgtype': 'markdown',
            'markdown': {
                'content': '\n'.join(content)
            }
        }

    def _build_dingtalk_payload(self, label, db_type, status, error, issue_count=None, report_url=None):
        content = [
            '### DBCheck 定时巡检通知',
            '---',
            '**数据库**: %s' % label,
            '**类型**: %s' % db_type,
            '**状态**: %s' % status,
        ]
        if issue_count is not None:
            content.append('**问题数**: %s' % issue_count)
        content.append('**时间**: %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        if error:
            content.append('**错误**: %s' % error[:200])
        if report_url:
            content.append('[查看巡检简报](%s)' % report_url)
        payload = {
            'msgtype': 'markdown',
            'markdown': {
                'title': 'DBCheck 巡检通知',
                'text': '\n'.join(content)
            },
            'at': {
                'atMobiles': self.at_mobiles,
                'isAtAll': self.is_at_all
            }
        }
        return payload

    def _build_custom_payload(self, label, db_type, status, error, issue_count=None, report_url=None):
        return {
            'label': label,
            'db_type': db_type,
            'status': status,
            'error': error,
            'issue_count': issue_count,
            'report_url': report_url,
            'timestamp': datetime.datetime.now().isoformat(),
            'message': 'DBCheck 定时巡检 %s: %s (%s)' % (status, label, db_type)
        }

    def _send_webhook(self, payload):
        try:
            data = json.dumps(payload).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
            req = Request(self.url, data=data, headers=headers)
            opener = _build_webhook_opener(self.proxy, self.verify_ssl, self.ca_cert)
            if opener is not None:
                if self.proxy:
                    # print('Webhook 通过代理发送: %s' % _normalize_proxy(self.proxy))
                    print('Webhook 通过代理发送')
                if self.ca_cert:
                    print('Webhook 使用自定义 CA 证书: %s' % self.ca_cert)
                elif not self.verify_ssl:
                    print('Webhook 已跳过 SSL 证书校验（不安全）')
                with opener.open(req, timeout=30) as resp:
                    result = resp.read().decode('utf-8')
            else:
                with urlopen(req, timeout=30) as resp:
                    result = resp.read().decode('utf-8')
            try:
                result_json = json.loads(result)
                errcode = result_json.get('errcode', 0)
                if errcode != 0:
                    errmsg = result_json.get('errmsg', '未知错误')
                    print('Webhook 发送失败: [%d] %s' % (errcode, errmsg))
                    return False
            except json.JSONDecodeError:
                pass
            print('Webhook 发送成功')
            return True
        except HTTPError as e:
            print('Webhook HTTP 错误: %d %s' % (e.code, e.reason))
            return False
        except URLError as e:
            reason = e.reason
            if isinstance(reason, ssl.SSLError) or 'CERTIFICATE_VERIFY_FAILED' in str(reason):
                print('Webhook SSL 证书校验失败: %s' % reason)
                hint = ('提示：若通过代理（尤其做了 SSL 解密），请在 Webhook 配置中指定 '
                        'CA 证书（ca_cert），或临时设置 verify_ssl=false 跳过校验。')
                print(hint)
            else:
                print('Webhook URL 错误: %s' % reason)
            return False
        except Exception as e:
            print('Webhook 发送异常: %s' % e)
            return False

    def send_markdown(self, title, md_text):
        """发送 markdown 通知（企业微信/钉钉/自定义 Webhook），返回 bool。

        与 send_alert（定时巡检通知固定文案）区分：供告警等场景自定义标题与内容。
        """
        if not self.url:
            print('Webhook 发送跳过: URL 未配置')
            return False
        if self.wtype == 'dingtalk':
            payload = {
                'msgtype': 'markdown',
                'markdown': {'title': title, 'text': md_text},
                'at': {'atMobiles': self.at_mobiles, 'isAtAll': self.is_at_all},
            }
        elif self.wtype == 'wecom':
            payload = {'msgtype': 'markdown', 'markdown': {'content': md_text}}
        else:
            payload = {
                'title': title,
                'message': md_text,
                'timestamp': datetime.datetime.now().isoformat(),
            }
        return self._send_webhook(payload)

    def test_connection(self):
        try:
            payload = {
                'msgtype': 'text',
                'text': {'content': 'DBCheck Webhook 测试消息 - %s' %
                         datetime.datetime.now().strftime('%H:%M:%S')}
            }
            return self._send_webhook(payload), 'Webhook 测试完成'
        except Exception as e:
            return False, str(e)


# ── API 路由支持 ───────────────────────────────────────────

# ═══════════════════════════════════════════════════════════
#  告警通知策略（Alert Notification Policy）
# ═══════════════════════════════════════════════════════════
# 策略只控制「哪些告警事件、哪些环境」发送外部通知（邮件 / Webhook），
# 不影响监控数据采集、大屏状态、告警历史与 SLA 统计（那些由统一采集器
# 独立落库，见 modules/monitor/unified_collector.py）。

# 告警事件编码：与大屏状态码及 modules/monitor/alert_notify.py 保持一致，
# 不擅自定义重复的告警级别。warn/crit/down 对应大屏三档告警状态；
# recovery/collect_error 是状态之外的独立事件（故障恢复 / 监控采集异常）；
# down_risk 是由可解释规则派生的「宕机风险」事件（见 alert_notify.py，
# 非虚假预测，也不把全部严重告警直接认定为宕机风险）。
ALERT_EVENT_CODES = ('warn', 'crit', 'down_risk', 'down', 'recovery', 'collect_error')

# 环境过滤编码：与数据源分组的标准环境一致（modules/pro/instance_manager.py
# 的 STANDARD_GROUPS）。过滤依据数据源真实 group 字段，不通过实例名称猜测。
ALERT_GROUP_CODES = ('production', 'test', 'development')

# 新配置默认策略：严重 + 宕机 + 恢复（需求推荐口径）。「恢复默认策略」
# 与未保存过策略的新安装使用它；旧版本升级走 legacy 推导，保持原行为。
DEFAULT_ALERT_POLICY = {
    'events': ['crit', 'down', 'recovery'],
    'groups': ['production', 'test', 'development'],  # 默认显式全选全部环境
    'confirm_count': 1,       # 连续异常确认次数（1 = 立即通知，防抖）
    'repeat_interval_s': 0,   # 持续异常重复通知间隔（秒；0 = 不重复推送）
    'down_confirm_count': 1,  # 宕机事件独立确认次数（不走普通指标防抖）
}


def normalize_alert_policy(raw):
    """校验并规范化告警通知策略。

    返回补全默认值后的策略 dict；输入无效时抛 ValueError（含中文说明），
    供 API 层转成明确的错误提示（无效或空策略不能静默吞掉）。

    环境筛选（groups）规则：
    - 未提供（None）→ 默认显式全选全部环境（生产/测试/开发）；
    - 显式空列表 [] → 视为未选任何环境，抛 ValueError（请至少选择一个环境）；
    - 旧版已保存的 ``groups: []``（空 = 全部环境）由 ``get_alert_policy``
      在读取时预转换为显式全选，保证升级后告警不漏发。
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError('告警通知策略必须是对象（JSON object）')
    events = raw.get('events')
    if events is None:
        events = DEFAULT_ALERT_POLICY['events']
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, (list, tuple)):
        raise ValueError('通知事件必须是列表')
    clean_events = []
    for e in events:
        e = str(e or '').strip()
        if e not in ALERT_EVENT_CODES:
            raise ValueError('未知通知事件: %s（可选: %s）'
                             % (e, ', '.join(ALERT_EVENT_CODES)))
        if e not in clean_events:
            clean_events.append(e)
    if not clean_events:
        raise ValueError('请至少选择一个通知事件（预警/严重/宕机风险/宕机/恢复/采集异常）')

    groups = raw.get('groups')
    if groups is None:
        groups = list(ALERT_GROUP_CODES)   # 未指定环境 → 默认显式全选
    if isinstance(groups, str):
        groups = [groups]
    if not isinstance(groups, (list, tuple)):
        raise ValueError('环境过滤必须是列表')
    clean_groups = []
    for g in groups:
        g = str(g or '').strip()
        if g not in ALERT_GROUP_CODES:
            raise ValueError('未知环境: %s（可选: %s）'
                             % (g, ', '.join(ALERT_GROUP_CODES)))
        if g not in clean_groups:
            clean_groups.append(g)
    if not clean_groups:
        # 环境筛选至少保留一个环境：空选择不允许保存（前端同步拦截）
        raise ValueError('请至少选择一个环境（生产/测试/开发）')

    def _int_field(v, name, lo, hi, default):
        try:
            n = int(v)
        except (TypeError, ValueError):
            n = default
        if n < lo or n > hi:
            raise ValueError('%s 须为 %d~%d 之间的整数（当前: %r）' % (name, lo, hi, v))
        return n

    return {
        'events': clean_events,
        'groups': clean_groups,
        'confirm_count': _int_field(raw.get('confirm_count', 1),
                                    '连续异常确认次数', 1, 10, 1),
        'repeat_interval_s': _int_field(raw.get('repeat_interval_s', 0),
                                        '重复通知间隔（秒）', 0, 86400, 0),
        'down_confirm_count': _int_field(raw.get('down_confirm_count', 1),
                                         '宕机事件独立确认次数', 1, 10, 1),
    }


def derive_legacy_alert_policy(monitor_alert=None):
    """旧版本兼容：未配置 alert_policy 时，从 notification.monitor_alert
    （enabled + min_level）推导等价策略，保证升级后保持原有通知行为，
    避免未经用户确认突然停止重要告警。

    - min_level=warn（旧默认）→ warn/crit/down + recovery
    - min_level=crit          → crit/down + recovery
    新事件（down_risk/collect_error）旧版不存在，推导结果不包含。
    """
    ma = monitor_alert or {}
    min_level = str(ma.get('min_level') or 'warn').strip().lower()
    if min_level == 'crit':
        events = ['crit', 'down', 'recovery']
    else:
        events = ['warn', 'crit', 'down', 'recovery']
    return {
        'events': events,
        'groups': list(ALERT_GROUP_CODES),   # 旧版无环境配置 → 显式全选，避免升级漏发
        'confirm_count': 1,
        'repeat_interval_s': 0,
        'down_confirm_count': 1,
        'source': 'legacy',
    }


def get_alert_policy():
    """返回当前生效的告警通知策略。

    已保存 alert_policy → 直接使用（source='saved'）；未保存或已保存策略
    无效 → 从旧版 monitor_alert 推导（source='legacy'），通知不被阻断。
    """
    try:
        cfg = _load_config()
    except Exception:
        cfg = {}
    raw = cfg.get('alert_policy')
    if raw:
        # 旧版兼容：已保存策略的空环境列表代表全部环境，读取时显式转换为
        # 全选（生产/测试/开发），避免被判空后回退 legacy 而丢失用户已存事件。
        if isinstance(raw, dict) and not (raw.get('groups') or []):
            raw = dict(raw)
            raw['groups'] = list(ALERT_GROUP_CODES)
        try:
            p = normalize_alert_policy(raw)
            p['source'] = 'saved'
            return p
        except ValueError:
            pass  # 已存策略无效：回退 legacy 推导，避免通知静默失效
    return derive_legacy_alert_policy(cfg.get('monitor_alert'))


def get_notifier_config():
    """获取通知配置（隐藏敏感信息），并附带当前生效的告警通知策略与默认策略。"""
    cfg = _load_config()
    if 'email' in cfg:
        cfg = dict(cfg)
        cfg['email'] = dict(cfg['email'])
        if 'password' in cfg['email']:
            cfg['email']['password'] = '***' if cfg['email']['password'] else ''
    cfg['alert_policy'] = get_alert_policy()
    cfg['alert_policy_default'] = {
        'events': list(DEFAULT_ALERT_POLICY['events']),
        'groups': list(DEFAULT_ALERT_POLICY['groups']),
        'confirm_count': DEFAULT_ALERT_POLICY['confirm_count'],
        'repeat_interval_s': DEFAULT_ALERT_POLICY['repeat_interval_s'],
        'down_confirm_count': DEFAULT_ALERT_POLICY['down_confirm_count'],
    }
    return cfg


def save_notifier_config(email_cfg=None, webhook_cfg=None, report_base_url=None,
                         alert_policy=None):
    """保存通知配置。

    ``report_base_url`` 为 None 表示「本次不改动该字段」（邮件 / Webhook 各自的
    保存请求不会带它，不能误清空）；传空字符串表示清空，回退到自动探测。
    ``alert_policy`` 为 None 表示本次不改动策略；传入 dict 时校验并持久化到
    notification.alert_policy 节点（重启后继续生效）。
    """
    cfg = _load_config()

    if email_cfg is not None:
        old_pwd = cfg.get('email', {}).get('password', '')
        cfg['email'] = dict(email_cfg)
        if not cfg['email'].get('password'):
            cfg['email']['password'] = old_pwd
        elif cfg['email']['password'] == '***':
            cfg['email']['password'] = old_pwd

    if webhook_cfg is not None:
        cfg['webhook'] = dict(webhook_cfg)

    if report_base_url is not None:
        val = str(report_base_url or '').strip().rstrip('/')
        if val:
            cfg['report_base_url'] = val
        else:
            cfg.pop('report_base_url', None)

    if alert_policy is not None:
        # normalize 抛 ValueError 时不写入，配置保持原样（调用方转 400 提示）
        cfg['alert_policy'] = normalize_alert_policy(alert_policy)

    return _save_config(cfg)


# ── 命令行测试 ───────────────────────────────────────────────

if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='RaccoonX 通知测试')
    parser.add_argument('--test-email', action='store_true', help='测试邮件发送')
    parser.add_argument('--test-webhook', action='store_true', help='测试 Webhook')
    parser.add_argument('--recipient', default='', help='测试收件人邮箱')
    args = parser.parse_args()

    cfg = _load_config()

    if args.test_email:
        notifier = EmailNotifier(cfg.get('email', {}))
        recipient = args.recipient or (notifier.recipients[0] if notifier.recipients else '')
        if not recipient:
            print('请指定 --recipient 参数')
        else:
            ok, msg = notifier.test_connection()
            print('SMTP 测试:', msg)
            if ok:
                ret, msg = notifier.send_report('测试数据库', 'MySQL', None,
                                    recipients=[recipient],
                                    custom_msg='<p>这是一封来自 DBCheck 的测试邮件。</p>')
                if not ret:
                    print('发送失败:', msg)

    if args.test_webhook:
        notifier = WebhookNotifier(cfg.get('webhook', {}))
        ok, msg = notifier.test_connection()
        print('Webhook 测试:', msg)
