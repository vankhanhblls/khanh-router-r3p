import os
import re
import threading

VERSION = '15.2.0'
CHANGELOG = (
    "15.2.0: Thêm vòng quay xử lý & chống nhấn đúp trên toàn bộ nút bấm, ẩn mục Toàn vẹn Firmware khỏi giao diện, "
    "bổ sung hệ thống kiểm tra & cập nhật firmware từ máy chủ (Thông báo có bản mới / Tự động / Thủ công, "
    "tự chọn đúng bản R3P hoặc R3G, đối chiếu SHA-256 & tương thích trước khi nạp), và tăng màn hình nhà phát triển sau đăng nhập lên 5 giây."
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
TXP_PRESETS = {"low": 14, "mid": 20, "high": 24, "max": 28}
WIFI_BOOST_COUNTRY = 'BO'
WIFI_BOOST_TXPOWER = 28

SETTINGS_DEF = {
    "internet_mode": "auto",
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
