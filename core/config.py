import os
import re
import threading

VERSION = '15.0.0'
CHANGELOG = (
    "15.0.0: Thêm nút Test Ping VPN ngay trang chủ, sửa triệt để lỗi không ping được máy chủ VPN/Proxy "
    "(ưu tiên IPv4, tự dự phòng DNS 1.1.1.1, hỗ trợ Cloudflare Trace + generate_204 + tương thích Xray), "
    "thêm Combobox chọn loại kết nối (Card 4G / USB 4G / USB Tethering / WAN DHCP / WAN PPPoE), "
    "hiển thị sơ đồ trực quan giao diện mạng thời gian thực (Realtime), mã hóa gói hệ thống & ký số RSA-2048 "
    "chống bung sửa ROM khi build, và hỗ trợ build thêm ROM cho Xiaomi Mi Router 3G (R3G)."
)

DEFAULT_USER = 'admin'
DEFAULT_PASS = 'admin'
DEFAULT_LAN_IP = '192.168.5.1'
DEFAULT_WIFI_SSID = 'KHANH'
DEFAULT_WIFI_PASS = '12345678'
TZ_VN = 'ICT-7'
ZONENAME_VN = 'Asia/Ho_Chi_Minh'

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
SMS_SENT_DB = f'{DATA_DIR}/sms_sent.json'

LOCK = threading.RLock()
APPLY_LOCK = threading.Lock()

# Regex validators
IP_RE = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$')
CIDR_RE = re.compile(r'^(\d{1,3}\.){3}\d{1,3}(/\d{1,2})?$')
MAC_RE = re.compile(r'^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$')
HOST_RE = re.compile(r'^[A-Za-z0-9._-]{1,253}$')
DOM_RE = re.compile(r'^[A-Za-z0-9._:*-]{1,200}$')
TZ_RE = re.compile(r'^[A-Za-z0-9+:,./<>-]{2,40}$')
PKG_RE = re.compile(r'^[a-z0-9][a-z0-9+._-]{0,63}$')
HT_RE = re.compile(r'^(NOHT|(HT|VHT|HE|EHT)(20|40|80|160))$')

PTYPES = {'http', 'https', 'socks4', 'socks5', 'vmess', 'vless'}
RADIOS = ('radio0', 'radio1')
TXP_PRESETS = {"low": 8, "mid": 14, "high": 20, "max": 0}

SETTINGS_DEF = {
    "internet_mode": "card4g",
    "global_on": False,
    "global_proxy": "",
    "failover": [],
    "dns_mode": "exit",
    "dns_custom": "1.1.1.1",
    "anti_dns_leak": True,
    "anti_ip_leak": True,
    "block_domains": [],
    "direct_domains": [],
    "direct_ips": [],
    "direct_ports": "",
    "udp_mode": "direct",
    "mux": False,
    "webrtc_all": True,
}

PRIVATE_NETS = (
    '192.168.0.0/16', '10.0.0.0/8', '127.0.0.0/8', '172.16.0.0/12', '169.254.0.0/16',
    '100.64.0.0/10', '224.0.0.0/4', '255.255.255.255', '0.0.0.0/8'
)
FAKE_NET = '198.18.0.0/15'
STUN_PORTS = '3478,3479,5349,5350,19302:19309'
TPROXY_MARK, TPROXY_TABLE = '0x20000/0x20000', '233'
