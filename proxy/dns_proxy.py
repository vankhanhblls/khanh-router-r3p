"""DNS Proxy UDP 5353 -> Xray TCP theo từng thiết bị / subnet.

Nâng cấp chống rò IP & cô lập thiết bị:
- Hoán đổi bảng định tuyến DNS (DNS_TABLE) nguyên tử — không bao giờ bị khoảng trống khi reload.
- Hỗ trợ ánh xạ theo IP + tra cứu ngược ARP->MAC (thiết bị đổi IP vẫn nhận đúng proxy DNS).
- Fail-Closed: khi proxy của thiết bị bị lỗi/chết (lport == -1), trả SERVFAIL ngay lập tức,
  TUYỆT ĐỐI KHÔNG rơi về dns_direct() làm lộ DNS/IP thật.
- Giới hạn TTL của bản ghi FakeDNS (198.18.0.0/15) xuống <= 15 giây để khi thiết bị đổi proxy,
  bộ nhớ đệm DNS trên điện thoại/máy tính tự làm mới nhanh mà không ảnh hưởng thiết bị khác.
- Xóa cache DNS chọn lọc theo từng cổng proxy thay vì xóa sạch cache của mọi thiết bị.
"""

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from core.config import IP_RE, MAC_RE
from core.shell import log, run

DNS_CACHE = {}
DNS_CACHE_LOCK = threading.Lock()
DNS_POOL = ThreadPoolExecutor(32)

# Snapshot nguyên tử: thay thế cả dict trong 1 phép gán
DNS_TABLE = {
    "ip_to_port": {},       # ip -> lport_dns (>0) hoặc -1 (fail-closed)
    "mac_to_port": {},      # MAC -> lport_dns (>0) hoặc -1 (fail-closed)
    "subnet_to_port": {},   # "192.168.1." -> lport_dns (>0) hoặc -1 (fail-closed)
    "bypass_ips": set(),
    "bypass_macs": set(),
    "direct_rules": [],
    "use_set": False,
}

FAKE_TTL_MAX = 15


def update_dns_table(ip_to_port, mac_to_port, subnet_to_port, bypass_ips, bypass_macs, direct_rules, use_set):
    global DNS_TABLE
    DNS_TABLE = {
        "ip_to_port": dict(ip_to_port),
        "mac_to_port": dict(mac_to_port),
        "subnet_to_port": dict(subnet_to_port),
        "bypass_ips": set(bypass_ips),
        "bypass_macs": set(bypass_macs),
        "direct_rules": [x.lower() for x in direct_rules],
        "use_set": bool(use_set),
    }


def invalidate_dns_cache(ports=None):
    """Xóa cache DNS: nếu truyền `ports` thì chỉ xóa cache của các proxy đó."""
    with DNS_CACHE_LOCK:
        if ports is None:
            DNS_CACHE.clear()
        else:
            pset = set(ports)
            for k in [k for k in DNS_CACHE if k[0] in pset]:
                DNS_CACHE.pop(k, None)


def _arp_mac_for_ip(ip):
    try:
        with open('/proc/net/arp') as f:
            next(f, None)
            for line in f:
                parts = line.split()
                if len(parts) >= 4 and parts[0] == ip and MAC_RE.match(parts[3]):
                    return parts[3].upper()
    except Exception:
        pass
    return ''


def resolve_client_dns_port(client_ip, tbl=None):
    """Trả về:
    - int > 0: cổng TCP DNS của Xray tương ứng proxy của thiết bị
    - -1: thiết bị thuộc diện bắt buộc qua proxy nhưng proxy đang lỗi/chết -> FAIL-CLOSED (SERVFAIL)
    - None: không thuộc diện chuyển hướng DNS qua proxy
    """
    t = tbl if tbl is not None else DNS_TABLE

    # 1. Kiểm tra Wi-Fi ảo (subnet không phải LAN chính hoặc subnet đã khóa)
    #    và thiết bị cụ thể
    mac = None
    if client_ip in t['bypass_ips']:
        return None

    if client_ip in t['ip_to_port']:
        return t['ip_to_port'][client_ip]

    # 2. Fallback qua ARP -> MAC (bắt trường hợp thiết bị vừa đổi IP hoặc đặt IP tĩnh)
    if t['mac_to_port'] or t['bypass_macs']:
        mac = _arp_mac_for_ip(client_ip)
        if mac:
            if mac in t['bypass_macs']:
                return None
            if mac in t['mac_to_port']:
                return t['mac_to_port'][mac]

    # 3. Kiểm tra subnet (Wi-Fi ảo hoặc Global LAN)
    for prefix, port in t['subnet_to_port'].items():
        if client_ip.startswith(prefix):
            return port

    return None


def recvall(sock, n):
    data = bytearray()
    while len(data) < n:
        packet = sock.recv(n - len(data))
        if not packet:
            return None
        data.extend(packet)
    return data


def dns_name(q):
    try:
        i, labs = 12, []
        n = len(q)
        while i < n and q[i]:
            l = q[i]
            if l & 0xC0:
                break
            labs.append(q[i + 1:i + 1 + l].decode('ascii', 'ignore').lower())
            i += l + 1
        return '.'.join(labs), i
    except Exception:
        return '', 0


def is_direct(name, rules=None):
    rlist = rules if rules is not None else DNS_TABLE['direct_rules']
    for r in rlist:
        if r.startswith('domain:'):
            x = r[7:]
            ok = name == x or name.endswith('.' + x)
        elif r.startswith('full:'):
            ok = name == r[5:]
        elif r.startswith('keyword:'):
            ok = r[8:] in name
        else:
            ok = r in name
        if ok:
            return True
    return False


def _dns_skip(b, i):
    n = len(b)
    while i < n:
        l = b[i]
        if l == 0:
            return i + 1
        if l & 0xC0 == 0xC0:
            return i + 2
        i += l + 1
    return n


def dns_a_records(resp):
    ips = []
    try:
        qd = int.from_bytes(resp[4:6], 'big')
        an = int.from_bytes(resp[6:8], 'big')
        i = 12
        for _ in range(qd):
            i = _dns_skip(resp, i) + 4
        for _ in range(an):
            i = _dns_skip(resp, i)
            t = int.from_bytes(resp[i:i + 2], 'big')
            rdl = int.from_bytes(resp[i + 8:i + 10], 'big')
            if t == 1 and rdl == 4:
                ips.append('.'.join(str(x) for x in resp[i + 10:i + 14]))
            i += 10 + rdl
    except Exception:
        pass
    return ips


def clamp_fakedns_ttl(resp, max_ttl=FAKE_TTL_MAX):
    """Nếu gói trả lời chứa IP thuộc dải FakeDNS (198.18.0.0/15), hạ TTL xuống <= max_ttl
    để thiết bị đổi proxy không bị treo DNS cache cũ trong nhiều phút."""
    try:
        buf = bytearray(resp)
        qd = int.from_bytes(buf[4:6], 'big')
        an = int.from_bytes(buf[6:8], 'big')
        i = 12
        for _ in range(qd):
            i = _dns_skip(buf, i) + 4
        is_fake = False
        for _ in range(an):
            i = _dns_skip(buf, i)
            if i + 10 > len(buf):
                break
            t = int.from_bytes(buf[i:i + 2], 'big')
            ttl = int.from_bytes(buf[i + 4:i + 8], 'big')
            rdl = int.from_bytes(buf[i + 8:i + 10], 'big')
            if t == 1 and rdl == 4 and i + 14 <= len(buf):
                if buf[i + 10] == 198 and buf[i + 11] in (18, 19):
                    is_fake = True
                    if ttl > max_ttl:
                        buf[i + 4:i + 8] = max_ttl.to_bytes(4, 'big')
            i += 10 + rdl
        return bytes(buf), is_fake
    except Exception:
        return resp, False


def build_servfail(query):
    """Trả về bản tin DNS SERVFAIL (RCODE=2) cho thiết bị đang bị fail-closed."""
    try:
        if len(query) < 12:
            return None
        rd = query[2] & 0x01
        flags = bytes([0x80 | rd, 0x82])  # QR=1, RA=1, RCODE=2 (SERVFAIL)
        qd = query[4:6]
        _, end_q = dns_name(query)
        qsec = query[12:end_q + 5] if end_q and end_q + 5 <= len(query) else b''
        return query[:2] + flags + qd + b'\x00' * 6 + qsec
    except Exception:
        return None


def dns_direct(data):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(3)
    try:
        s.sendto(data, ('127.0.0.1', 53))
        return s.recvfrom(4096)[0]
    except Exception:
        return None
    finally:
        s.close()


def handle_dns_req(data, addr, udp_sock, lport_dns, tbl):
    # Fail-closed: proxy của thiết bị đang chết -> trả SERVFAIL, KHÔNG bao giờ lộ DNS thật
    if lport_dns == -1:
        sf = build_servfail(data)
        if sf:
            try:
                udp_sock.sendto(sf, addr)
            except Exception:
                pass
        return

    name, _ = dns_name(data)
    if name and is_direct(name, tbl['direct_rules']):
        r = dns_direct(data)
        if r:
            if tbl['use_set']:
                for ip in dns_a_records(r):
                    if IP_RE.match(ip):
                        run(['ipset', 'add', 'khanh_direct', ip, 'timeout', '3600', '-exist'], 3)
            udp_sock.sendto(r, addr)
        return

    key = (lport_dns, bytes(data[12:]))
    now = time.time()
    with DNS_CACHE_LOCK:
        c = DNS_CACHE.get(key)
    if c and c[0] > now:
        udp_sock.sendto(data[:2] + c[1][2:], addr)
        return

    tcp_sock = None
    try:
        tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp_sock.settimeout(4)
        tcp_sock.connect(('127.0.0.1', lport_dns))
        tcp_sock.sendall(len(data).to_bytes(2, 'big') + data)
        rl = recvall(tcp_sock, 2)
        if rl:
            resp = recvall(tcp_sock, int.from_bytes(rl, 'big'))
            if resp:
                resp, is_fake = clamp_fakedns_ttl(bytes(resp))
                udp_sock.sendto(resp, addr)
                if len(resp) > 12 and (resp[3] & 0x0F) == 0 and int.from_bytes(resp[6:8], 'big') > 0:
                    ttl_cache = FAKE_TTL_MAX if is_fake else 60
                    with DNS_CACHE_LOCK:
                        if len(DNS_CACHE) > 3000:
                            DNS_CACHE.clear()
                        DNS_CACHE[key] = (now + ttl_cache, resp)
    except Exception:
        # Không fallback sang DNS gốc -> trả SERVFAIL để tránh rò IP
        sf = build_servfail(data)
        if sf:
            try:
                udp_sock.sendto(sf, addr)
            except Exception:
                pass
    finally:
        if tcp_sock:
            tcp_sock.close()


def dns_filter(q):
    """Chặn phản hồi AAAA (28) và HTTPS/SVCB (65) để ép thiết bị dùng IPv4/TCP qua proxy."""
    try:
        i, n = 12, len(q)
        while i < n and q[i]:
            i += q[i] + 1
        if i + 5 <= n and int.from_bytes(q[i + 1:i + 3], 'big') in (28, 65) and int.from_bytes(q[4:6], 'big') == 1:
            return q[:2] + b'\x81\x80' + q[4:6] + b'\x00' * 6 + q[12:i + 5]
    except Exception:
        pass
    return None


def _dns_loop():
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    udp_sock.bind(('0.0.0.0', 5353))
    while True:
        try:
            data, addr = udp_sock.recvfrom(4096)
            tbl = DNS_TABLE
            lport_dns = resolve_client_dns_port(addr[0], tbl)
            if lport_dns is not None:
                fr = dns_filter(data)
                if fr:
                    udp_sock.sendto(fr, addr)
                else:
                    DNS_POOL.submit(handle_dns_req, data, addr, udp_sock, lport_dns, tbl)
        except Exception:
            pass


def dns_worker():
    while True:
        try:
            _dns_loop()
        except Exception as e:
            log('dns_worker:', e)
        time.sleep(3)
