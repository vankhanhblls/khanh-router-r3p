import os
import re
import threading

VERSION = '11.0.0'
CHANGELOG = (
    "11.0.0: Thêm Proxy/VPN Server tích hợp (SOCKS5/HTTP/VLESS/VMess) & quay đa luồng PPPoE (MACVLAN + Policy Routing, "
    "tự sinh Link Cục bộ LAN và Link Công khai Public IP, tự mở cổng tường lửa & đổi IP từng luồng); "
    "xóa hẳn 2 Wi-Fi gốc mặc định và phát sẵn bằng Wi-Fi ảo khi mới nạp ROM; "
    "sửa triệt để lỗi không quét được sóng Wi-Fi ở màn hình đăng ký (tích hợp rpcd-mod-iwinfo/iwinfo/iw + fallback 3 tầng)."
)

UPDATE_APP_URL = 'https://api.github.com/repos/vankhanhblls/router/contents/app.py'
UPDATE_HTML_URL = 'https://api.github.com/repos/vankhanhblls/router/contents/index.html'
UPDATE_PAGE = 'https://github.com/vankhanhblls/router'
GITHUB_TOKEN = os.environ.get('KHANH_GITHUB_TOKEN', '')

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_FILE = os.path.join(ROOT_DIR, 'app.py')
DIR = ROOT_DIR

DATA_DIR = '/root/router_ui'
try:
    os.makedirs(DATA_DIR, exist_ok=True)
    _t = os.path.join(DATA_DIR, '.w')
    with open(_t, 'w'):
        pass
    os.remove(_t)
except Exception:
    DATA_DIR = os.path.join(DIR, 'router_ui_data')
    os.makedirs(DATA_DIR, exist_ok=True)

LOG_FILE = '/tmp/khanh_router.log'
PROXY_DB = f'{DATA_DIR}/proxy_data.json'
AUTH_DB = f'{DATA_DIR}/auth.json'
LTE_DB = f'{DATA_DIR}/lte.json'
SETUP_DB = f'{DATA_DIR}/setup.json'
SETUP_LOG = '/tmp/setup_install.log'
USAGE_DB = f'{DATA_DIR}/usage.json'
FACTORY_SNAP = f'{DATA_DIR}/factory_config.tar.gz'
SSH_OPEN_FLAG = f'{DATA_DIR}/ssh_open.txt'
TS_SSH_FLAG = f'{DATA_DIR}/ts_ssh_on.txt'
ATTACK_NO_RESET_FLAG = f'{DATA_DIR}/no_auto_reset.txt'

UPD_TMP = '/tmp/krouter_update'
UPD_MARK = f'{DATA_DIR}/upd_pending.json'
UPD_BK = f'{DATA_DIR}/backup'

KEEP_FILES = (
    'app.py', 'index.html', 'core', 'proxy', 'network', 'system', 'web', 'workers',
    'static', 'templates', 'factory_config.tar.gz', 'update_token.txt', 'license_url.txt',
    'allowed_hosts.txt', 'device_id.txt', 'no_auto_reset.txt', 'backup', '__pycache__'
)

LOCK = threading.RLock()
APPLY_LOCK = threading.Lock()

# Regex validators
IP_RE = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$')
CIDR_RE = re.compile(r'^(\d{1,3}\.){3}\d{1,3}(/\d{1,2})?$')
MAC_RE = re.compile(r'^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$')
HOST_RE = re.compile(r'^[A-Za-z0-9._-]{1,253}$')
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
DOM_RE = re.compile(r'^[A-Za-z0-9._:*-]{1,200}$')
TZ_RE = re.compile(r'^[A-Za-z0-9+:,./<>-]{2,40}$')
DT_RE = re.compile(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$')
VER_OK = re.compile(r'^\d+(\.\d+){1,3}$')
PKG_RE = re.compile(r'^[a-z0-9][a-z0-9+._-]{0,63}$')
TG_TOK = re.compile(r'^\d{5,}:[\w-]{20,}$')
TG_CHAT = re.compile(r'^-?\d{3,}$')
HT_RE = re.compile(r'^(NOHT|(HT|VHT|HE|EHT)(20|40|80|160))$')

PTYPES = {'http', 'https', 'socks4', 'socks5', 'vmess', 'vless'}
RADIOS = ('radio0', 'radio1')
TXP_PRESETS = {"low": 8, "mid": 14, "high": 20, "max": 0}
ZONES = {'UTC-7': 'Asia/Ho_Chi_Minh', 'UTC-0': 'UTC'}

SETTINGS_DEF = {
    "global_on": False,
    "global_proxy": "",
    "failover": [],
    "dns_mode": "exit",
    "dns_custom": "1.1.1.1",
    "block_domains": [],
    "health_min": 5,
    "direct_domains": [],
    "direct_ips": [],
    "direct_ports": "",
    "udp_mode": "direct",
    "mux": False,
    "new_dev_mode": "allow",
    "new_dev_fallback": "block",
    "rotate_time_on": False,
    "rotate_min": 30,
    "rotate_dead_on": False,
    "rotate_pool": "failover",
    "rotate_scope": "all",
    "webrtc_all": False,
    "new_dev_exempt": "cam,ipc,nvr,dvr,hik,dahua,ezviz,imou,tuya,xmeye,reolink,tapo,yoosee,v380",
    "tg_on": False,
    "tg_token": "",
    "tg_chat": "",
    "upd_check": True,
    "upd_auto": False,
    "upd_url": "",
}

PRIVATE_NETS = (
    '192.168.0.0/16', '10.0.0.0/8', '127.0.0.0/8', '172.16.0.0/12', '169.254.0.0/16',
    '100.64.0.0/10', '224.0.0.0/4', '255.255.255.255', '0.0.0.0/8'
)
ISO_NETS = ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12', '169.254.0.0/16', '100.64.0.0/10')
FAKE_NET = '198.18.0.0/15'
# Mở rộng STUN/TURN ports chống rò rỉ WebRTC hiệu quả hơn
STUN_PORTS = '3478,3479,5349,5350,19302:19309'
TPROXY_MARK, TPROXY_TABLE = '0x20000/0x20000', '233'

TS_IF = 'tailscale0'
TS_PROXY_PORT = 38117
TS_TUN_CONF = '/tmp/.khanh_ts_tun.json'
TS_PROXY_VARS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy')

LICENSE_URL = ''.join((
    "https://script.goo", "gle.com/macros/s/", "AKfycbwpNB2mZV4sT5YT", "XEIHNW0_aVNJamFJtEPR",
    "WNtGkiF4Z3A-zvXVfcqY", "mJ95pl1KOVhwYw", "/exec"
))


def update_token():
    t = GITHUB_TOKEN.strip() or os.environ.get('KHANH_UPDATE_TOKEN', '').strip()
    if not t:
        try:
            with open(os.path.join(DATA_DIR, 'update_token.txt')) as f:
                t = f.read().strip()
        except Exception:
            t = ''
    return t if re.match(r'^[\w-]{20,255}$', t) else ''
