import json
import os
import random
import re
import shutil
import socket
import threading
import time

from core.config import DOM_RE, IP_RE, MAC_RE, TIME_RE
from core.shell import bad, good, later, read_text, run_cmd, run_rc, uci
from core.store import load_proxy_data, save_proxy_data
from proxy.engine import apply_all, reapply_later
from proxy.firewall import sync_extra

TPROXY_OK = None
IPSET_OK = None
BRIDGE_ISO_OK = None
IPT_EXT_OK = None

AW = {"t": 0, "v": None}
PING = {"ms": None, "t": 0}

CAM_DOMAINS = [
    'domain:ezvizlife.com', 'domain:ys7.com', 'domain:hik-connect.com', 'domain:hikvision.com',
    'domain:imoulife.com', 'domain:imou.com', 'domain:easy4ip.com', 'domain:lechange.com', 'domain:lechange.cn',
    'domain:dahuasecurity.com', 'domain:dahuatech.com', 'domain:dahua.com', 'keyword:easy4ip', 'keyword:dahua',
    'keyword:imou', 'keyword:lechange', 'domain:tuya.com', 'domain:tuyaus.com', 'domain:tuyaeu.com',
    'domain:xmeye.net', 'domain:xmcsrv.net',
]
CAM_PORTS = ['554', '8554', '8000', '34567', '37777', '37778']


def reset_caps():
    global TPROXY_OK, IPSET_OK, BRIDGE_ISO_OK, IPT_EXT_OK
    TPROXY_OK = IPSET_OK = BRIDGE_ISO_OK = IPT_EXT_OK = None


def lan_net():
    ip = (uci('get', 'network.lan.ipaddr') or '192.168.1.1').split('/')[0]
    return ip.rsplit('.', 1)[0], ip


def _ipt_try(cmd_add):
    return (
        run_rc(
            "iptables -w -t filter -N __khe; %s; r=$?; iptables -w -t filter -F __khe; iptables -w -t filter -X __khe; exit $r"
            % cmd_add
        )
        == 0
    )


def has_ipt_ext():
    global IPT_EXT_OK
    if IPT_EXT_OK is None:
        IPT_EXT_OK = _ipt_try(
            "iptables -w -A __khe -p udp -m multiport --dports 1,2 -j RETURN && "
            "iptables -w -A __khe -m mac --mac-source 00:11:22:33:44:55 -j RETURN"
        )
    return IPT_EXT_OK


def has_ip6_ext():
    return (
        run_rc(
            "ip6tables -w -t filter -N __kh6; ip6tables -w -A __kh6 -m mac --mac-source 00:11:22:33:44:55 "
            "-j REJECT --reject-with icmp6-adm-prohibited; r=$?; ip6tables -w -F __kh6; ip6tables -w -X __kh6; exit $r"
        )
        == 0
    )


def has_ip_full():
    return 'iproute2' in run_cmd("ip -V").lower()


def has_tproxy():
    global TPROXY_OK
    if TPROXY_OK is None:
        TPROXY_OK = (
            run_rc(
                "iptables -w -t mangle -N __khtp; iptables -w -t mangle -A __khtp -p udp -j TPROXY "
                "--on-port 65000 --tproxy-mark 0x20000/0x20000; r=$?; iptables -w -t mangle -F __khtp; "
                "iptables -w -t mangle -X __khtp; exit $r"
            )
            == 0
        )
    return TPROXY_OK


def has_ipset():
    global IPSET_OK
    if IPSET_OK is None:
        IPSET_OK = False
        if shutil.which('ipset'):
            run_cmd("ipset create khanh_direct hash:ip timeout 3600 -exist")
            IPSET_OK = (
                run_rc(
                    "iptables -w -t filter -N __khs; iptables -w -t filter -A __khs -m set --match-set khanh_direct dst -j RETURN; "
                    "r=$?; iptables -w -t filter -F __khs; iptables -w -t filter -X __khs; exit $r"
                )
                == 0
            )
    return IPSET_OK


def has_bridge_iso():
    global BRIDGE_ISO_OK
    if BRIDGE_ISO_OK is None:
        BRIDGE_ISO_OK = bool(shutil.which('nft')) and run_rc("nft add table bridge __khiso && nft delete table bridge __khiso") == 0
    return BRIDGE_ISO_OK


def wan_info(name):
    try:
        return json.loads(run_cmd(f"ubus call network.interface.{name} status"))
    except Exception:
        return {}


def wwan_merged_status():
    """Hợp nhất trạng thái `wwan` với sub-interface động `wwan_4` (proto mbim/qmi trên OpenWrt)."""
    st = wan_info('wwan') or {}
    st4 = wan_info('wwan_4') or {}
    if not st4:
        return st
    merged = dict(st)
    if st4.get('up'):
        merged['up'] = True
    if not merged.get('l3_device') and st4.get('l3_device'):
        merged['l3_device'] = st4['l3_device']
    if not merged.get('ipv4-address') and st4.get('ipv4-address'):
        merged['ipv4-address'] = st4['ipv4-address']
    if not _gw_of(merged) and _gw_of(st4):
        merged['route'] = list(merged.get('route') or []) + list(st4.get('route') or [])
    if not merged.get('dns-server') and st4.get('dns-server'):
        merged['dns-server'] = st4['dns-server']
    if not merged.get('uptime') and st4.get('uptime'):
        merged['uptime'] = st4['uptime']
    if st4.get('errors') and not merged.get('errors'):
        merged['errors'] = st4['errors']
    return merged


def default_dev():
    best = None
    for line in run_cmd("ip -4 route show default").splitlines():
        m, mm = re.search(r'dev (\S+)', line), re.search(r'metric (\d+)', line)
        if m:
            met = int(mm.group(1)) if mm else 0
            if best is None or met < best[0]:
                best = (met, m.group(1))
    return best[1] if best else ''


def _gw_of(st):
    return next((r.get('nexthop') for r in st.get('route', []) if r.get('target') == '0.0.0.0'), '')


def active_wan(force=False):
    now = time.time()
    if not force and AW['v'] and now - AW['t'] < 4:
        return AW['v']
    info = {'wan': wan_info('wan'), 'wwan': wwan_merged_status()}
    dd = default_dev()
    pick = next((n for n in ('wan', 'wwan') if dd and info[n].get('up') and info[n].get('l3_device') == dd), None)
    if not pick:
        pick = next((n for n in ('wan', 'wwan') if info[n].get('up')), 'wan')
    st = info[pick]
    v = {
        "name": pick,
        "st": st,
        "dev": st.get('l3_device', ''),
        "up": bool(st.get('up')),
        "ip": (st.get('ipv4-address') or [{}])[0].get('address', ''),
        "gw": _gw_of(st),
    }
    AW.update(t=now, v=v)
    return v


def wan_dev():
    return active_wan()['dev']


def wan_devs():
    out = []
    for st in (wan_info('wan'), wwan_merged_status()):
        d = st.get('l3_device', '')
        if d and d not in out:
            out.append(d)
    return out


def generate_mac(vendor):
    ouis = {
        "apple": ["00:1C:B3", "40:30:04", "88:1F:A1"],
        "samsung": ["00:09:DD", "00:16:32", "94:8B:C1"],
        "huawei": ["00:1E:10", "10:47:80"],
        "cisco": ["00:40:96", "00:00:0C"],
    }
    prefix = random.choice(ouis.get(vendor, ["02:00:00", "06:00:00"]))
    suffix = ":".join([f"{random.randint(0, 255):02x}" for _ in range(3)])
    return f"{prefix}:{suffix}"


def get_cpu_data():
    try:
        with open('/proc/stat', 'r') as f:
            parts = f.readline().split()
            return float(parts[4]), sum(float(x) for x in parts[1:8])
    except Exception:
        return 0, 0


def get_connected_devices():
    devices = []
    try:
        with open('/tmp/dhcp.leases', 'r') as f:
            for line in f.readlines():
                parts = line.strip().split()
                if len(parts) >= 4:
                    devices.append({
                        "mac": parts[1].upper(),
                        "ip": parts[2],
                        "name": parts[3] if parts[3] != "*" else "Unknown",
                    })
    except Exception:
        pass
    return devices


def bridge_macs():
    out = []
    try:
        for n in os.listdir('/sys/class/net'):
            if os.path.isdir(f'/sys/class/net/{n}/bridge'):
                m = read_text(f'/sys/class/net/{n}/address').lower()
                if MAC_RE.match(m) and m not in out:
                    out.append(m)
    except Exception:
        pass
    return out


def arp_devices():
    """Thiết bị đang có trong bảng ARP của các bridge LAN (bắt được cả thiết bị đặt IP tĩnh)."""
    out = []
    try:
        with open('/proc/net/arp') as f:
            next(f, None)
            for line in f:
                p = line.split()
                if len(p) >= 6 and p[2] == '0x2' and p[5].startswith('br-') and IP_RE.match(p[0]) and MAC_RE.match(p[3]):
                    out.append({"mac": p[3].upper(), "ip": p[0], "name": "Unknown"})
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


def get_leases():
    L = {}
    for line in uci('show', 'dhcp').splitlines():
        m = re.match(r"dhcp\.(lease_\w+)\.(\w+)='?(.*?)'?$", line)
        if m:
            L.setdefault(m[1], {})[m[2]] = m[3]
    return [{"id": k, **v} for k, v in L.items()]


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


# ---- Network & Device management actions ----

def act_wan(d):
    pr = d.get('proto')
    if pr not in ('dhcp', 'pppoe', 'static'):
        return bad("Giao thức không hợp lệ")
    uci('set', f'network.wan.proto={pr}')
    if pr == 'pppoe':
        uci('set', f"network.wan.username={d.get('user', '')}")
        uci('set', f"network.wan.password={d.get('pass', '')}")
        # Đồng bộ tài khoản PPPoE sang cấu hình Proxy Server (chế độ đơn luồng)
        try:
            from network.pppoe_multi import normalize_pppoe_cfg
            pd = load_proxy_data()
            pc = normalize_pppoe_cfg(pd.get('pppoe_multi'))
            pc['shared_user'] = str(d.get('user', '') or '').strip()
            pc['shared_pass'] = str(d.get('pass', '') or '').strip()
            pd['pppoe_multi'] = pc
            save_proxy_data(pd)
        except Exception:
            pass
    if pr == 'static':
        if not all(IP_RE.match(d.get(k, '')) for k in ('ip', 'mask', 'gw')):
            return bad("IP / Netmask / Gateway không hợp lệ")
        for k, o in (('ip', 'ipaddr'), ('mask', 'netmask'), ('gw', 'gateway')):
            uci('set', f'network.wan.{o}={d[k]}')
    uci('commit', 'network')
    later("/etc/init.d/network restart")
    reapply_later(25)
    return good("Đã lưu WAN, mạng sẽ khởi động lại...")


def act_dns(d):
    ds = [x for x in d.get('dns', '').replace(',', ' ').split() if IP_RE.match(x)]
    uci('delete', 'network.wan.dns')
    if ds:
        uci('set', 'network.wan.peerdns=0')
        for x in ds:
            uci('add_list', f'network.wan.dns={x}')
    else:
        uci('delete', 'network.wan.peerdns')
    uci('commit', 'network')
    later("/etc/init.d/network restart")
    reapply_later(25)
    return good("Đã lưu DNS")


def act_lan(d):
    if not IP_RE.match(d.get('ip', '')):
        return bad("IP không hợp lệ")
    uci('set', f"network.lan.ipaddr={d['ip']}")
    uci('commit', 'network')
    later("/etc/init.d/network restart")
    reapply_later(25)
    return good(f"Đang đổi IP LAN thành {d['ip']}, hãy truy cập lại bằng IP mới")


def act_lease_add(d):
    mac, ip = d.get('mac', '').upper(), d.get('ip', '')
    if not (MAC_RE.match(mac) and IP_RE.match(ip)):
        return bad("MAC hoặc IP không hợp lệ")
    s = 'lease_' + mac.replace(':', '')
    name = re.sub(r'[^\w.-]', '', d.get('name', ''))[:32] or 'device'
    for k, v in ((f'dhcp.{s}', 'host'), (f'dhcp.{s}.mac', mac), (f'dhcp.{s}.ip', ip), (f'dhcp.{s}.name', name)):
        uci('set', f'{k}={v}')
    uci('commit', 'dhcp')
    later("/etc/init.d/dnsmasq reload", 1)
    return good("Đã gắn IP tĩnh cho thiết bị")


def act_lease_del(d):
    if not re.match(r'^lease_\w+$', d.get('id', '')):
        return bad("ID không hợp lệ")
    uci('delete', f"dhcp.{d['id']}")
    uci('commit', 'dhcp')
    later("/etc/init.d/dnsmasq reload", 1)
    return good("Đã xóa IP tĩnh")


def act_forward_add(d):
    f = {
        "name": re.sub(r'[^\w .-]', '', d.get('name', ''))[:30] or 'rule',
        "proto": d.get('proto', 'tcp'),
        "ext": str(d.get('ext', '')),
        "ip": d.get('ip', ''),
        "port": str(d.get('port', '')),
    }
    if f['proto'] not in ('tcp', 'udp', 'both') or not (f['ext'].isdigit() and f['port'].isdigit() and IP_RE.match(f['ip'])):
        return bad("Dữ liệu không hợp lệ")
    pd = load_proxy_data()
    pd['forwards'].append(f)
    save_proxy_data(pd)
    threading.Thread(target=sync_extra, daemon=True).start()
    return good("Đã thêm Port Forward")


def act_forward_del(d):
    pd = load_proxy_data()
    i = int(d.get('i', -1))
    if 0 <= i < len(pd['forwards']):
        pd['forwards'].pop(i)
        save_proxy_data(pd)
        threading.Thread(target=sync_extra, daemon=True).start()
    return good("Đã xóa")


def act_block(d):
    mac = d.get('mac', '').upper()
    if not MAC_RE.match(mac):
        return bad("MAC không hợp lệ")
    pd = load_proxy_data()
    b = set(pd['blocked'])
    b.discard(mac) if mac in b else b.add(mac)
    pd['blocked'] = sorted(b)
    save_proxy_data(pd)
    sync_extra()
    return good("Đã chặn thiết bị" if mac in b else "Đã bỏ chặn thiết bị")


def act_dev_meta(d):
    """Tên hiển thị, cô lập thiết bị, hẹn giờ chặn, hạn mức."""
    mac = str(d.get('mac', '')).upper()
    if not MAC_RE.match(mac):
        return bad("MAC không hợp lệ")
    pd = load_proxy_data()
    m = dict(pd['devices'].get(mac, {}))
    if 'alias' in d:
        m['alias'] = re.sub(r'[\x00-\x1f<>]', '', str(d['alias'])).strip()[:40]
    if 'isolate' in d:
        m['isolate'] = bool(d['isolate'])
    if 'sched' in d:
        sc = d['sched'] or {}
        on = bool(sc.get('on'))
        days = sorted({int(x) for x in sc.get('days', []) if str(x).isdigit() and 0 <= int(x) <= 6})
        st, en = str(sc.get('start', '22:00')), str(sc.get('end', '06:00'))
        if not (TIME_RE.match(st) and TIME_RE.match(en)):
            return bad("Giờ không hợp lệ (HH:MM)")
        if on and (not days or st == en):
            return bad("Hãy chọn ít nhất 1 ngày và giờ bắt đầu khác giờ kết thúc")
        m['sched'] = {"on": on, "days": days, "start": st, "end": en}
    if 'quota' in d:
        try:
            q = max(0, min(10000000, int(float(d.get('quota') or 0))))
        except Exception:
            return bad("Hạn mức không hợp lệ")
        m['quota'] = q
    if not m.get('alias') and not m.get('isolate') and not (m.get('sched') or {}).get('on') and not m.get('quota'):
        pd['devices'].pop(mac, None)
    else:
        pd['devices'][mac] = m
    save_proxy_data(pd)
    threading.Thread(target=sync_extra, daemon=True).start()
    return good("Đã cập nhật thiết bị")


def act_dev_wol(d):
    from network.wifi import get_virtual_wifis

    mac = str(d.get('mac', '')).upper()
    if not MAC_RE.match(mac):
        return bad("MAC không hợp lệ")
    pkt = b'\xff' * 6 + bytes.fromhex(mac.replace(':', '')) * 16
    targets = {'255.255.255.255'}
    try:
        targets.add(lan_net()[0] + '.255')
        for v in get_virtual_wifis():
            if v.get('ip'):
                targets.add(v['ip'].rsplit('.', 1)[0] + '.255')
    except Exception:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        for t in targets:
            for port in (9, 7):
                try:
                    s.sendto(pkt, (t, port))
                except Exception:
                    pass
    finally:
        s.close()
    return good(f"Đã gửi gói đánh thức tới {mac}")


def act_cam_preset(d):
    cur = [x.strip() for x in str(d.get('domains', '')).replace(',', '\n').splitlines() if DOM_RE.match(x.strip())]
    ports = [x for x in re.sub(r'[^0-9,:]', '', str(d.get('ports', ''))).split(',') if x]
    return {
        "ok": True,
        "domains": '\n'.join(dict.fromkeys(cur + CAM_DOMAINS)),
        "ports": ','.join(dict.fromkeys(ports + CAM_PORTS)),
        "msg": 'Đã thêm preset — bấm "Lưu & áp dụng" để có hiệu lực',
    }
