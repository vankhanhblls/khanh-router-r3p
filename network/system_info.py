"""Thông tin hệ thống, đầu vào Internet (DHCP / PPPoE / 4G), LAN và danh sách thiết bị đang kết nối."""

import json
import os
import re

from core.config import DEFAULT_LAN_IP, IP_RE, MAC_RE
from core.shell import bad, good, later, read_text, run, run_cmd, uci
from core.store import load_proxy_data, save_proxy_data

PING = {"ms": None, "t": 0}


def get_cpu_data():
    try:
        with open('/proc/stat') as f:
            p = list(map(float, f.readline().split()[1:8]))
            return p[3] + p[4], sum(p)
    except Exception:
        return 0.0, 1.0


def get_mem():
    try:
        with open('/proc/meminfo') as f:
            m = {k.rstrip(':'): int(v) for k, v, *_ in (line.split() for line in f)}
        tot, av = m['MemTotal'], m.get('MemAvailable', m['MemFree'])
        return round((tot - av) / tot * 100, 1), f"{(tot - av) // 1024}/{tot // 1024} MB"
    except Exception:
        return 0.0, "0/0 MB"


def get_uptime():
    try:
        return int(float(open('/proc/uptime').read().split()[0]))
    except Exception:
        return 0


def get_temp():
    for i in range(4):
        p = f'/sys/class/thermal/thermal_zone{i}/temp'
        if os.path.exists(p):
            try:
                v = int(open(p).read().strip())
                return round(v / 1000 if v > 1000 else v, 1)
            except Exception:
                pass
    return None


def get_conns():
    try:
        return int(open('/proc/sys/net/netfilter/nf_conntrack_count').read())
    except Exception:
        return 0


def wan_info(name='wan'):
    try:
        return json.loads(run_cmd(f"ubus call network.interface.{name} status") or '{}')
    except Exception:
        return {}


def wwan_merged_status():
    """Hợp nhất trạng thái `wwan` với sub-interface động `wwan_4` (MBIM/QMI 4G)."""
    st = wan_info('wwan') or {}
    sub = wan_info('wwan_4') or {}
    if not sub:
        return st
    merged = dict(st)
    if sub.get('up'):
        merged['up'] = True
    if not merged.get('ipv4-address') and sub.get('ipv4-address'):
        merged['ipv4-address'] = sub['ipv4-address']
    if not merged.get('route') and sub.get('route'):
        merged['route'] = sub['route']
    if not merged.get('dns-server') and sub.get('dns-server'):
        merged['dns-server'] = sub['dns-server']
    if not merged.get('l3_device') and sub.get('l3_device'):
        merged['l3_device'] = sub['l3_device']
    if not merged.get('uptime') and sub.get('uptime'):
        merged['uptime'] = sub['uptime']
    return merged


def _gw_of(st):
    for r in st.get('route', []):
        if r.get('target') == '0.0.0.0':
            return r.get('nexthop', '')
    return ''


def active_wan(refresh=False):
    w, ww = wan_info('wan'), wwan_merged_status()
    dev = ''
    for line in run_cmd("ip -4 route show default").splitlines():
        m = re.search(r'\bdev\s+(\S+)', line)
        if m:
            dev = m.group(1)
            break
    if dev and dev in (ww.get('l3_device'), ww.get('device')):
        name, st = 'wwan', ww
    elif dev and dev in (w.get('l3_device'), w.get('device')):
        name, st = 'wan', w
    elif w.get('up'):
        name, st = 'wan', w
    elif ww.get('up'):
        name, st = 'wwan', ww
    else:
        name, st = 'wan', w
    ip = (st.get('ipv4-address') or [{}])[0].get('address', '')
    return {
        "name": name,
        "st": st,
        "dev": st.get('l3_device') or st.get('device') or dev or '',
        "up": bool(st.get('up')),
        "ip": ip,
        "gw": _gw_of(st),
    }


def wan_dev():
    return active_wan()['dev'] or uci('get', 'network.wan.device') or 'eth0'


def wan_devs():
    ds = []
    for n in ('wan', 'wwan', 'wwan_4'):
        st = wan_info(n)
        for k in ('l3_device', 'device'):
            v = st.get(k)
            if v and v not in ds:
                ds.append(v)
    return ds or [wan_dev()]


def has_tproxy():
    """Kiểm tra thực tế router có hỗ trợ iptables UDP TPROXY (iptables-mod-tproxy + kmod-ipt-tproxy) hay không."""
    out = run_cmd("iptables -j TPROXY -h 2>&1")
    if '--on-port' not in out:
        return False
    try:
        if os.path.exists('/proc/net/ip_tables_targets'):
            if 'TPROXY' in open('/proc/net/ip_tables_targets').read():
                return True
    except Exception:
        pass
    chk = run_cmd(
        "(modprobe xt_TPROXY 2>/dev/null || true); "
        "iptables -w -t mangle -N _KH_TP_CHK 2>/dev/null; "
        "iptables -w -t mangle -A _KH_TP_CHK -p udp -j TPROXY --on-port 20000 --on-ip 127.0.0.1 --tproxy-mark 0x20000/0x20000 2>/dev/null && echo KH_TP_OK; "
        "iptables -w -t mangle -F _KH_TP_CHK 2>/dev/null; "
        "iptables -w -t mangle -X _KH_TP_CHK 2>/dev/null"
    )
    return 'KH_TP_OK' in chk


def has_ipset():
    return False


def has_ipt_ext():
    return 'mac' in run_cmd("iptables -m mac -h 2>&1")


def lan_net():
    ip = uci('get', 'network.lan.ipaddr') or DEFAULT_LAN_IP
    return ip.rsplit('.', 1)[0], ip


def lan_info():
    ip = uci('get', 'network.lan.ipaddr') or DEFAULT_LAN_IP
    mask = uci('get', 'network.lan.netmask') or '255.255.255.0'
    start = uci('get', 'dhcp.lan.start') or '100'
    limit = uci('get', 'dhcp.lan.limit') or '150'
    dns = uci('get', 'network.wan.dns') or ''
    return {"ip": ip, "mask": mask, "dhcp_start": start, "dhcp_limit": limit, "dns": dns}


def get_leases():
    return []


def bridge_macs():
    ms = set()
    try:
        for n in os.listdir('/sys/class/net'):
            if n.startswith('br-'):
                v = read_text(f'/sys/class/net/{n}/address').lower()
                if MAC_RE.match(v):
                    ms.add(v)
    except Exception:
        pass
    return ms


def get_connected_devices():
    devs = []
    if os.path.exists('/tmp/dhcp.leases'):
        for line in open('/tmp/dhcp.leases'):
            p = line.split()
            if len(p) >= 4:
                devs.append({"mac": p[1].upper(), "ip": p[2], "name": p[3] if p[3] != '*' else 'Thiết bị'})
    return devs


def arp_devices():
    out = []
    try:
        with open('/proc/net/arp') as f:
            next(f, None)
            for line in f:
                p = line.split()
                if len(p) >= 6 and p[2] == '0x2' and p[5].startswith('br-') and IP_RE.match(p[0]) and MAC_RE.match(p[3]):
                    out.append({"mac": p[3].upper(), "ip": p[0], "name": "Thiết bị"})
    except Exception:
        pass
    return out


def all_seen_devices():
    m = {}
    for c in arp_devices() + get_connected_devices():
        m[c['mac']] = c
    for b in bridge_macs():
        m.pop(b.upper(), None)
    return list(m.values())


def read_netdev(dev):
    try:
        with open('/proc/net/dev') as f:
            for line in f:
                if line.strip().startswith(dev + ':'):
                    x = line.split(':', 1)[1].split()
                    return int(x[0]), int(x[8])
    except Exception:
        pass
    return 0, 0


# ---- Actions: Đầu vào Internet (DHCP / PPPoE) & LAN ----

def detect_actual_wan_source(aw, wan_proto=''):
    """Xác định ĐÚNG loại kết nối thực tế đang hoạt động (tránh hiển thị sai Card 4G khi đang chạy dây WAN)."""
    if not aw or not aw.get('up'):
        return {"kind": "none", "label": "Chưa có kết nối", "dev": (aw or {}).get('dev', '')}
    dev = str(aw.get('dev') or '')
    if aw.get('name') == 'wan':
        pr = wan_proto or uci('get', 'network.wan.proto') or 'dhcp'
        if pr == 'pppoe':
            return {"kind": "pppoe", "label": "Cáp quang WAN (PPPoE)", "dev": dev}
        return {"kind": "dhcp", "label": "Cáp mạng WAN (DHCP)", "dev": dev}
    wproto = (uci('get', 'network.wwan.proto') or '').lower()
    if dev.startswith('usb') or wproto == 'dhcp':
        return {"kind": "usb4g", "label": "USB 4G / USB Tethering", "dev": dev}
    return {"kind": "card4g", "label": "Card 4G / 5G", "dev": dev}


def act_wan(d):
    from proxy.engine import reapply_later

    pr = d.get('proto')
    if pr not in ('dhcp', 'pppoe'):
        return bad("Chỉ hỗ trợ DHCP hoặc PPPoE")
    uci('delete', 'network.wan.disabled')
    uci('set', 'network.wan.auto=1')
    uci('set', f'network.wan.proto={pr}')
    uci('set', 'network.wan.metric=10')
    uci('set', 'network.wan.defaultroute=1')
    if pr == 'pppoe':
        user = str(d.get('user', '')).strip()
        pw = str(d.get('pass', ''))
        if not user:
            return bad("Vui lòng nhập tài khoản PPPoE")
        uci('set', f'network.wan.username={user}')
        uci('set', f'network.wan.password={pw}')
        vlan = str(d.get('vlan', '')).strip()
        if vlan.isdigit() and 1 <= int(vlan) <= 4094:
            cur_dev = (uci('get', 'network.wan.device') or 'wan').split('.')[0]
            uci('set', f'network.wan.device={cur_dev}.{vlan}')
    else:
        uci('delete', 'network.wan.username')
        uci('delete', 'network.wan.password')
    if uci('get', 'network.wwan') == 'interface':
        uci('set', 'network.wwan.disabled=1')
        uci('set', 'network.wwan.auto=0')
        uci('set', 'network.wwan.metric=50')
        uci('set', 'network.wwan.defaultroute=0')
    uci('commit', 'network')
    pd = load_proxy_data()
    pd['settings']['internet_mode'] = pr
    save_proxy_data(pd)
    later("ifdown wwan 2>/dev/null; ifdown wwan_4 2>/dev/null; /etc/init.d/network reload; sleep 1; ifup wan", 1)
    reapply_later(18)
    return good("Đã khóa sang đầu vào WAN " + pr.upper() + ", đang kết nối…")


def get_board_model():
    """Đọc tên phần cứng thực tế (Xiaomi Mi Router 3 Pro / Xiaomi Mi Router 3G / ...)."""
    for p in ('/tmp/sysinfo/model', '/proc/device-tree/model'):
        if os.path.exists(p):
            try:
                v = open(p, 'rb').read().replace(b'\x00', b'').decode('utf-8', 'ignore').strip()
                if v:
                    return v
            except Exception:
                pass
    return 'KHANH 4G Router'


def _detect_usb_net_iface():
    """Tìm giao diện mạng USB RNDIS/CDC-Ether/HiLink (usb0, eth1...) nếu đang cắm."""
    try:
        for n in sorted(os.listdir('/sys/class/net')):
            if n.startswith('usb') or (n.startswith('eth') and n not in ('eth0',)):
                lp = os.path.realpath(f'/sys/class/net/{n}/device')
                if '/usb' in lp or n.startswith('usb'):
                    return n
    except Exception:
        pass
    return ''


def act_wan_mode(d):
    """Chủ động chọn phương thức kết nối Internet:
    - auto: Tự động (ưu tiên 4G/USB, tự dùng cáp WAN nếu cắm)
    - card4g / usb4g / usb_tether: KHÓA CỨNG cổng dây WAN (disabled=1, auto=0), chỉ chạy 4G/USB!
    - dhcp / pppoe: KHÓA CỨNG cổng 4G/USB (disabled=1, auto=0), chỉ chạy dây WAN!
    """
    from proxy.engine import reapply_later

    mode = str(d.get('mode', '')).strip().lower()
    if mode not in ('auto', 'card4g', 'usb4g', 'usb_tether', 'dhcp', 'pppoe'):
        return bad("Phương thức kết nối không hợp lệ")

    pd = load_proxy_data()
    pd['settings']['internet_mode'] = mode
    save_proxy_data(pd)

    MODE_LABELS = {
        'auto': 'Tự động (4G / USB / WAN)',
        'card4g': 'Chỉ dùng Card 4G / 5G (MBIM / QMI)',
        'usb4g': 'Chỉ dùng USB 4G (Dongle / HiLink / NCM)',
        'usb_tether': 'Chỉ dùng USB Tethering (Chia sẻ mạng USB)',
        'dhcp': 'Chỉ dùng WAN DHCP (Cáp mạng)',
        'pppoe': 'Chỉ dùng WAN PPPoE (Cáp quang)',
    }

    if mode == 'auto':
        if uci('get', 'network.wan') == 'interface':
            uci('delete', 'network.wan.disabled')
            uci('set', 'network.wan.auto=1')
            uci('set', 'network.wan.metric=30')
            uci('set', 'network.wan.defaultroute=1')
        if uci('get', 'network.wan6') == 'interface':
            uci('delete', 'network.wan6.disabled')
            uci('set', 'network.wan6.auto=1')
        if uci('get', 'network.wwan') == 'interface':
            uci('delete', 'network.wwan.disabled')
            uci('set', 'network.wwan.auto=1')
            uci('set', 'network.wwan.metric=10')
            uci('set', 'network.wwan.defaultroute=1')
        uci('commit', 'network')
        later("/etc/init.d/network reload; sleep 1; ifup wwan 2>/dev/null; ifup wan 2>/dev/null", 1)
        reapply_later(18)
        return good(f"Đã bật chế độ {MODE_LABELS['auto']}")

    if mode in ('dhcp', 'pppoe'):
        if mode == 'pppoe' and not uci('get', 'network.wan.username'):
            return good("Đã chọn chế độ WAN PPPoE — hãy nhập tài khoản/mật khẩu rồi bấm Lưu & Quay PPPoE")
        uci('delete', 'network.wan.disabled')
        uci('set', 'network.wan.auto=1')
        uci('set', f'network.wan.proto={mode}')
        uci('set', 'network.wan.metric=10')
        uci('set', 'network.wan.defaultroute=1')
        if uci('get', 'network.wwan') == 'interface':
            uci('set', 'network.wwan.disabled=1')
            uci('set', 'network.wwan.auto=0')
            uci('set', 'network.wwan.metric=50')
            uci('set', 'network.wwan.defaultroute=0')
        uci('commit', 'network')
        later("ifdown wwan 2>/dev/null; ifdown wwan_4 2>/dev/null; /etc/init.d/network reload; sleep 1; ifup wan", 1)
        reapply_later(18)
        return good(f"Đã chuyển đầu vào Internet sang {MODE_LABELS[mode]} (đã tắt cổng 4G/USB)")

    # Chế độ Card 4G, USB 4G hoặc USB Tethering: TẮT HẲN cổng WAN dây (disabled=1, auto=0) để cắm dây không tự chạy!
    if uci('get', 'network.wan') == 'interface':
        uci('set', 'network.wan.disabled=1')
        uci('set', 'network.wan.auto=0')
        uci('set', 'network.wan.metric=50')
        uci('set', 'network.wan.defaultroute=0')
    if uci('get', 'network.wan6') == 'interface':
        uci('set', 'network.wan6.disabled=1')
        uci('set', 'network.wan6.auto=0')

    wan_if = uci('get', 'network.wan.device') or uci('get', 'network.wan.ifname') or 'wan'
    teardown_wan = (
        f"ifdown wan 2>/dev/null; ifdown wan6 2>/dev/null; "
        f"ip route del default dev {wan_if} 2>/dev/null; ip route del default dev eth0.2 2>/dev/null; "
    )

    if mode == 'usb_tether':
        udev = _detect_usb_net_iface() or 'usb0'
        uci('set', 'network.wwan=interface')
        uci('delete', 'network.wwan.disabled')
        uci('set', 'network.wwan.auto=1')
        uci('set', 'network.wwan.proto=dhcp')
        uci('set', f'network.wwan.device={udev}')
        uci('set', f'network.wwan.ifname={udev}')
        uci('set', 'network.wwan.metric=10')
        uci('set', 'network.wwan.defaultroute=1')
        uci('commit', 'network')
        later(teardown_wan + "/etc/init.d/network reload; sleep 1; ifup wwan", 1)
        reapply_later(18)
        return good(f"Đã chuyển sang {MODE_LABELS[mode]} ({udev}) và khóa cổng WAN dây")

    if uci('get', 'network.wwan') == 'interface':
        uci('delete', 'network.wwan.disabled')
        uci('set', 'network.wwan.auto=1')
        uci('set', 'network.wwan.metric=10')
        uci('set', 'network.wwan.defaultroute=1')
        uci('commit', 'network')
        later(teardown_wan + "/etc/init.d/network reload; sleep 1; ifup wwan", 1)
        reapply_later(18)
        return good(f"Đã khóa sang {MODE_LABELS[mode]} (đã tắt cổng WAN dây)")
    uci('commit', 'network')
    later(teardown_wan + "/etc/init.d/network reload", 1)
    return good(f"Đã khóa chế độ {MODE_LABELS[mode]} (đã tắt cổng WAN dây) — hãy cấu hình 4G và bấm Lưu & Kết nối 4G")


def act_lan(d):
    from proxy.engine import reapply_later

    ip = str(d.get('ip', '')).strip()
    mask = str(d.get('mask', '255.255.255.0')).strip() or '255.255.255.0'
    if not (IP_RE.match(ip) and IP_RE.match(mask)):
        return bad("Địa chỉ IP hoặc Netmask không hợp lệ")
    uci('set', f'network.lan.ipaddr={ip}')
    uci('set', f'network.lan.netmask={mask}')

    ds = [x for x in str(d.get('dns', '')).replace(',', ' ').split() if IP_RE.match(x)]
    uci('delete', 'network.wan.dns')
    if ds:
        uci('set', 'network.wan.peerdns=0')
        for x in ds:
            uci('add_list', f'network.wan.dns={x}')
    else:
        uci('delete', 'network.wan.peerdns')

    try:
        st = max(2, min(240, int(d.get('dhcp_start') or 100)))
        lm = max(10, min(240, int(d.get('dhcp_limit') or 150)))
        uci('set', f'dhcp.lan.start={st}')
        uci('set', f'dhcp.lan.limit={lm}')
        uci('commit', 'dhcp')
    except Exception:
        pass

    uci('commit', 'network')
    later("/etc/init.d/network restart && /etc/init.d/dnsmasq restart", 1)
    reapply_later(20)
    return good(f"Đã lưu LAN ({ip}) — truy cập lại theo địa chỉ mới nếu bạn đã đổi IP")


def act_block(d):
    from proxy.firewall import sync_extra

    mac = str(d.get('mac', '')).upper()
    if not MAC_RE.match(mac):
        return bad("MAC không hợp lệ")
    pd = load_proxy_data()
    b = set(pd['blocked'])
    b.discard(mac) if mac in b else b.add(mac)
    pd['blocked'] = sorted(b)
    save_proxy_data(pd)
    sync_extra()
    return good("Đã chặn thiết bị" if mac in b else "Đã bỏ chặn thiết bị")


def get_hw_nat_state():
    """Đọc trạng thái Tăng tốc phần cứng NAT (Software & Hardware Flow Offloading) từ UCI firewall."""
    sw = (uci('get', 'firewall.@defaults[0].flow_offloading') or '').strip()
    hw = (uci('get', 'firewall.@defaults[0].flow_offloading_hw') or '').strip()
    return {
        "enabled": (sw == '1' or hw == '1'),
        "sw": sw == '1',
        "hw": hw == '1',
    }


def act_hw_nat(d):
    """Bật / tắt Tăng tốc phần cứng NAT (Hardware Flow Offloading) để tăng tốc độ truyền tải Internet."""
    from proxy.engine import reapply_later

    en = bool(d.get('enabled'))
    val = '1' if en else '0'
    uci('set', f'firewall.@defaults[0].flow_offloading={val}')
    uci('set', f'firewall.@defaults[0].flow_offloading_hw={val}')
    uci('commit', 'firewall')
    later('/etc/init.d/firewall reload', 0.5)
    reapply_later(3)
    msg = (
        "Đã BẬT Tăng tốc phần cứng NAT (Flow Offloading)"
        if en else
        "Đã TẮT Tăng tốc phần cứng NAT"
    )
    return {"ok": True, "msg": msg, "hw_nat": get_hw_nat_state()}


def _probe_public_ipv4(proxy_args=None):
    """Lấy địa chỉ IPv4 công khai thực tế (kèm quốc gia, nhà mạng ISP & độ trễ ms) bằng curl."""
    import shutil
    import time
    from proxy.smart_egress import _CC_NAMES

    if not shutil.which('curl'):
        return {"ok": False, "ip": "", "country": "", "isp": "", "ms": -1, "error": "Thiếu công cụ curl"}

    args = list(proxy_args or [])
    endpoints = (
        ('ip-api', 'http://ip-api.com/json/?fields=status,query,country,countryCode,isp,org'),
        ('cf-ip', 'https://1.1.1.1/cdn-cgi/trace'),
        ('ipwho', 'https://ipwho.is/'),
        ('ipify', 'https://api.ipify.org?format=json'),
    )
    for kind, url in endpoints:
        t0 = time.time()
        extra = ['-k'] if url.startswith('https://') else []
        res = run(['curl', '-4', '-s', '-L', '-m', '6', *extra, *args, url], 9)
        ms = max(1, int((time.time() - t0) * 1000))
        if not res:
            continue
        if kind == 'cf-ip':
            kv = {}
            for ln in res.splitlines():
                if '=' in ln:
                    k, v = ln.split('=', 1)
                    kv[k.strip()] = v.strip()
            ip = kv.get('ip', '')
            if IP_RE.match(ip):
                loc = kv.get('loc', '').upper()
                return {"ok": True, "ip": ip, "country": _CC_NAMES.get(loc, loc), "isp": "", "ms": ms, "error": ""}
            continue
        try:
            j = json.loads(res)
        except Exception:
            continue
        if not isinstance(j, dict):
            continue
        if kind == 'ip-api' and j.get('status') == 'success' and IP_RE.match(str(j.get('query') or '')):
            return {
                "ok": True,
                "ip": str(j['query']),
                "country": str(j.get('country') or ''),
                "isp": str(j.get('isp') or j.get('org') or ''),
                "ms": ms,
                "error": "",
            }
        if kind == 'ipwho' and j.get('success') is True and IP_RE.match(str(j.get('ip') or '')):
            conn = j.get('connection') or {}
            return {
                "ok": True,
                "ip": str(j['ip']),
                "country": str(j.get('country') or ''),
                "isp": str(conn.get('isp') or conn.get('org') or ''),
                "ms": ms,
                "error": "",
            }
        if kind == 'ipify' and IP_RE.match(str(j.get('ip') or '')):
            return {"ok": True, "ip": str(j['ip']), "country": "", "isp": "", "ms": ms, "error": ""}

    return {"ok": False, "ip": "", "country": "", "isp": "", "ms": -1, "error": "Không lấy được IPv4 công khai"}


def act_net_ip(d):
    """Kiểm tra địa chỉ IPv4 công khai thực tế (cả qua VPN đang chạy lẫn đường mạng gốc WAN/4G)."""
    from proxy.xray_mgr import any_xray_running, get_active_local_http_proxy

    vpn_running = any_xray_running()
    live_pid, live_hp = get_active_local_http_proxy()
    vpn_res = None
    vpn_name = ''

    if live_pid and live_hp:
        pd = load_proxy_data()
        px = next((x for x in pd.get('proxies', []) if x['id'] == live_pid), None)
        vpn_name = (px or {}).get('name') or live_pid
        vpn_res = _probe_public_ipv4(['-x', f'http://127.0.0.1:{live_hp}'])
    elif vpn_running:
        vpn_res = {"ok": False, "ip": "", "country": "", "isp": "", "ms": -1, "error": "Hãy khởi động lại VPN để bật cổng đo IPv4 nội bộ"}

    wan_res = _probe_public_ipv4(None)
    eff_ip = (vpn_res.get('ip') if (vpn_res and vpn_res.get('ok')) else '') or (wan_res.get('ip') if wan_res.get('ok') else '')
    protected = bool(
        vpn_res and vpn_res.get('ok') and (
            (not wan_res.get('ok')) or (vpn_res.get('ip') != wan_res.get('ip'))
        )
    )
    return {
        "ok": True,
        "vpn_running": bool(vpn_running),
        "vpn_name": vpn_name,
        "vpn": vpn_res,
        "wan": wan_res,
        "effective_ip": eff_ip,
        "protected": protected,
    }


def act_net_ping(d):
    """Kiểm tra Ping trực quan: đo chuỗi gói tin TCP (qua VPN hoặc trực tiếp WAN/4G) + ICMP Ping tới tên miền / IP."""
    import shutil
    from core.config import HOST_RE
    from proxy.parser import resolve_host_ipv4, tcp_ping
    from proxy.smart_egress import tcp_ping_via_http_proxy
    from proxy.xray_mgr import get_active_local_http_proxy

    raw = str(d.get('host', '')).strip()
    if '://' in raw:
        raw = raw.split('://', 1)[1]
    raw = raw.split('/', 1)[0].strip()
    port_from_host = 0
    if ':' in raw and raw.count(':') == 1:
        h_part, p_part = raw.split(':', 1)
        if p_part.isdigit() and 1 <= int(p_part) <= 65535:
            raw = h_part.strip()
            port_from_host = int(p_part)

    if not raw or not HOST_RE.match(raw):
        return bad("Vui lòng nhập tên miền hoặc địa chỉ IP hợp lệ (vd: 1.1.1.1 hoặc google.com)")

    try:
        count = max(1, min(10, int(d.get('count') or 4)))
    except Exception:
        count = 4

    try:
        port_raw = d.get('port', port_from_host or 443)
        tcp_port = int(port_raw) if str(port_raw).strip() != '' else 0
        if not (0 <= tcp_port <= 65535):
            tcp_port = 0
    except Exception:
        tcp_port = 443

    route_req = str(d.get('route') or 'auto').strip().lower()
    if route_req not in ('auto', 'vpn', 'direct'):
        route_req = 'auto'

    live_pid, live_hp = get_active_local_http_proxy()
    use_vpn_tcp = bool(live_hp and (route_req == 'vpn' or (route_req == 'auto' and live_hp > 0)))
    if route_req == 'vpn' and not live_hp:
        return bad("VPN chưa bật hoặc chưa sẵn sàng cổng cục bộ — hãy bật/khởi động lại VPN hoặc chọn đường Mạng gốc WAN")

    resolved_ip = resolve_host_ipv4(raw)
    target = resolved_ip or raw

    # 1. Đo chuỗi gói tin TCP (hiển thị biểu đồ cột trực quan từng gói!)
    tcp_samples = []
    if tcp_port > 0:
        for _ in range(count):
            if use_vpn_tcp:
                ms = tcp_ping_via_http_proxy(raw, tcp_port, '127.0.0.1', live_hp, timeout=3.5)
            else:
                ms = tcp_ping(target, tcp_port, to=3.5)
            tcp_samples.append(ms)

    tcp_ok_vals = [x for x in tcp_samples if x >= 0]
    tcp_sent = len(tcp_samples)
    tcp_ok = len(tcp_ok_vals)
    tcp_loss_pct = int(round((tcp_sent - tcp_ok) * 100 / tcp_sent)) if tcp_sent > 0 else 100
    tcp_min = min(tcp_ok_vals) if tcp_ok_vals else None
    tcp_avg = round(sum(tcp_ok_vals) / len(tcp_ok_vals), 1) if tcp_ok_vals else None
    tcp_max = max(tcp_ok_vals) if tcp_ok_vals else None
    tcp_jitter = round(sum(abs(tcp_ok_vals[i] - tcp_ok_vals[i - 1]) for i in range(1, len(tcp_ok_vals))) / (len(tcp_ok_vals) - 1), 1) if len(tcp_ok_vals) >= 2 else 0.0
    tcp_ms = int(round(tcp_avg)) if tcp_avg is not None else -1

    # 2. Đo ICMP Ping (trực tiếp từ nhân router)
    output = ''
    sent = count
    received = 0
    min_ms = avg_ms = max_ms = None
    icmp_samples = []

    if shutil.which('ping'):
        if os.name == 'nt':
            cmd = ['ping', '-n', str(count), '-w', '3000', target]
        else:
            cmd = ['ping', '-c', str(count), '-W', '3', target]
        output = run(cmd, timeout=max(10, count * 4 + 4))
        times = [round(float(x), 1) for x in re.findall(r'time[=<]\s*([0-9]+(?:\.[0-9]+)?)\s*ms', output, re.I)]
        icmp_samples = times[:count]
        m_rx = re.search(r'(\d+)\s+(?:packets\s+)?received', output, re.I) or re.search(r'Received\s*=\s*(\d+)', output, re.I)
        if m_rx:
            received = int(m_rx.group(1))
        elif times:
            received = len(times)
        m_stat = re.search(r'=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)', output)
        if m_stat:
            min_ms = round(float(m_stat.group(1)), 1)
            avg_ms = round(float(m_stat.group(2)), 1)
            max_ms = round(float(m_stat.group(3)), 1)
        elif times:
            min_ms = round(min(times), 1)
            avg_ms = round(sum(times) / len(times), 1)
            max_ms = round(max(times), 1)

    loss_pct = int(round((sent - min(sent, received)) * 100 / sent)) if sent > 0 else 100
    reachable = bool(received > 0 or tcp_ok > 0)

    return {
        "ok": True,
        "host": raw,
        "ip": resolved_ip or (raw if IP_RE.match(raw) else ''),
        "route_used": "vpn" if use_vpn_tcp else "direct",
        "reachable": reachable,
        "sent": sent,
        "received": received,
        "loss_pct": loss_pct,
        "min_ms": min_ms,
        "avg_ms": avg_ms,
        "max_ms": max_ms,
        "icmp_samples": icmp_samples,
        "tcp_port": tcp_port,
        "tcp_ms": tcp_ms,
        "tcp_samples": tcp_samples,
        "tcp_sent": tcp_sent,
        "tcp_ok": tcp_ok,
        "tcp_loss_pct": tcp_loss_pct,
        "tcp_min": tcp_min,
        "tcp_avg": tcp_avg,
        "tcp_max": tcp_max,
        "tcp_jitter": tcp_jitter,
        "output": output or "(Không có phản hồi từ lệnh ping)",
    }
