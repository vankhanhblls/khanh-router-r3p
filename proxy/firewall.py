"""Quản lý tường lửa iptables/ip6tables, khóa chống lộ IP gốc (Fail-Closed Kill-Switch),
hoán đổi chuỗi nguyên tử (0ms gap) và xả conntrack chọn lọc theo đúng thiết bị thay đổi.
"""

import json
import os
import re
import shlex
import shutil
import time

from core.config import (
    CIDR_RE,
    FAKE_NET,
    IP_RE,
    ISO_NETS,
    MAC_RE,
    PRIVATE_NETS,
    STUN_PORTS,
    TPROXY_MARK,
    TPROXY_TABLE,
)
from core.shell import log, run_batch, run_cmd, uci_dump
from core.store import get_proxy_ports, load_proxy_data
from proxy.dns_proxy import update_dns_table

# Trạng thái định tuyến trước đó để tính chính xác thiết bị/subnet NÀO thay đổi
PREV_STATE = {
    "dev_routes": {},     # mac -> (use_proxy, proxy_id, ip, webrtc)
    "wifi_routes": {},    # subnet -> (proxy_id, webrtc)
    "global": None,       # (global_on, global_proxy)
    "global_opts": None,  # (udp_mode, dips, dp, use_set, webrtc_all)
}

SCHED_ACTIVE = set()
QUOTA_ACTIVE = set()
ISO_SIG = None
ACCT = {"t": 0, "d": {}}
CT = {"t": 0, "v": {}}


def chain_cmds(tbl, name, hook, v6=False, pos=1):
    t = f"{'ip6tables' if v6 else 'iptables'} -w -t {tbl}"
    return [
        f"{t} -N {name} 2>/dev/null",
        f"{t} -F {name}",
        f"while {t} -D {hook} -j {name} 2>/dev/null; do :; done",
        f"{t} -I {hook} {pos} -j {name}",
    ]


def atomic_chain_cmds(tbl, name, hook, rules, v6=False, pos=1):
    """Hoán đổi chuỗi nguyên tử (Zero-Gap Swap):
    Dựng đầy đủ luật vào chuỗi tạm `<name>_N` khi chuỗi cũ `<name>` vẫn đang bảo vệ 100% lưu lượng,
    chèn `<name>_N` lên vị trí đầu tiên rồi mới gỡ chuỗi cũ và đổi tên `<name>_N` -> `<name>`.
    Các thiết bị không thay đổi proxy không bao giờ bị hở mạng dù chỉ 1 mili-giây!
    """
    t = f"{'ip6tables' if v6 else 'iptables'} -w -t {tbl}"
    tmp = f"{name}_N"
    cmds = [
        f"while {t} -D {hook} -j {tmp} 2>/dev/null; do :; done",
        f"{t} -N {tmp} 2>/dev/null",
        f"{t} -F {tmp}",
    ]
    for r in rules:
        cmds.append(f"{t} -A {tmp} {r}")
    cmds += [
        f"{t} -I {hook} {pos} -j {tmp}",
        f"while {t} -D {hook} -j {name} 2>/dev/null; do :; done",
        f"{t} -F {name} 2>/dev/null",
        f"{t} -X {name} 2>/dev/null",
        f"{t} -E {tmp} {name} 2>/dev/null || true",
    ]
    return cmds


def _src_match(mac=None, ip=None, use_mac=True):
    """Ưu tiên khớp theo MAC trên LAN (miễn nhiễm đổi IP / tránh gán nhầm thiết bị khác),
    fallback theo IP nếu router không có module xt_mac hoặc đối tượng là subnet."""
    if use_mac and mac and MAC_RE.match(mac):
        return f"-m mac --mac-source {mac}"
    if ip and CIDR_RE.match(ip):
        return f"-s {ip}"
    return ''


def _current_ip_map():
    """Tổng hợp bản đồ MAC -> IP từ cả DHCP leases, bảng ARP và static leases."""
    from network.system_info import all_seen_devices, get_leases
    m = {}
    for l in get_leases():
        mac, ip = (l.get('mac') or '').upper(), l.get('ip', '')
        if MAC_RE.match(mac) and IP_RE.match(ip):
            m[mac] = ip
    for c in all_seen_devices():
        mac, ip = c.get('mac', '').upper(), c.get('ip', '')
        if MAC_RE.match(mac) and IP_RE.match(ip):
            m[mac] = ip
    return m


def compute_routing_plan(data, ports, ready_pids):
    """Tính toán kế hoạch định tuyến đầy đủ, tách rõ:
    - Nguồn có proxy sống (`dev_src`, `wifi_src`, `g_src`)
    - Nguồn phải qua proxy nhưng proxy chết/thiếu (`dev_dead`, `wifi_dead`, `g_dead`) -> FAIL-CLOSED!
    - Nguồn bỏ qua proxy khi bật Toàn mạng (`bypass_macs`, `bypass_ips`)
    - Mục tiêu chặn IPv6 (`v6_macs`, `v6_vlans`) và chặn WebRTC (`webrtc_rules`)
    """
    from network.system_info import lan_net
    from network.wifi import get_virtual_wifis

    s = data['settings']
    pre, _ = lan_net()
    lan_subnet = f"{pre}.0/24"
    cur_ip = _current_ip_map()

    wifi_prefixes = []
    wifi_src = []     # (subnet, pid)
    wifi_dead = []    # subnet
    wifi_v6_prefixes = set()
    webrtc_subnets = []

    for subnet, cfg in data.get('wifi_proxies', {}).items():
        if not CIDR_RE.match(subnet):
            continue
        pid, wr = (cfg, False) if isinstance(cfg, str) else (cfg.get('proxy_id') or '', bool(cfg.get('block_webrtc')))
        prefix = subnet.split('.0/24')[0] + '.'
        if pid or wr:
            wifi_prefixes.append(prefix)
        if wr:
            webrtc_subnets.append(subnet)
        if pid:
            wifi_v6_prefixes.add(prefix)
            if pid in ports and pid in ready_pids:
                wifi_src.append((subnet, pid))
            else:
                wifi_dead.append(subnet)

    dev_src = []      # (mac, ip, pid)
    dev_dead = []     # (mac, ip)
    v6_macs = []
    webrtc_devs = []  # (mac, ip)
    bypass_macs = []
    bypass_ips = []

    gp = s.get('global_proxy') or ''
    g_wanted = bool(s.get('global_on'))
    g_on = bool(g_wanted and gp in ports and gp in ready_pids)
    g_dead = [lan_subnet] if (g_wanted and not g_on) else []
    g_src = [(lan_subnet, gp)] if g_on else []

    for mac_raw, r in data.get('rules', {}).items():
        mac = mac_raw.upper()
        if not MAC_RE.match(mac):
            continue
        ip = cur_ip.get(mac) or r.get('ip', '')
        ip = ip if IP_RE.match(ip or '') else ''
        in_vwifi = bool(ip and any(ip.startswith(p) for p in wifi_prefixes))

        if in_vwifi:
            # Thiết bị đang ở trong Wi-Fi ảo đã khóa định tuyến -> nhường cho luật Wi-Fi ảo
            continue

        use_px = bool(r.get('use_proxy'))
        pid = str(r.get('proxy_id') or '')

        if use_px or r.get('block_webrtc'):
            v6_macs.append(mac)
        if r.get('block_webrtc'):
            webrtc_devs.append((mac, ip))

        if use_px:
            if pid and pid in ports and pid in ready_pids:
                dev_src.append((mac, ip, pid))
            else:
                # FAIL-CLOSED: thiết bị được yêu cầu đi proxy nhưng proxy mất/chết -> CHẶN WAN, không rò IP gốc!
                dev_dead.append((mac, ip))
        elif g_wanted:
            # Thiết bị được đặt rõ ràng là "Mạng gốc" khi Toàn mạng đang bật
            if mac not in bypass_macs:
                bypass_macs.append(mac)
            if ip and ip not in bypass_ips:
                bypass_ips.append(ip)

    # Virtual WiFi bridge names cần chặn IPv6
    v6_vlans = []
    for v in get_virtual_wifis():
        if v.get('ip') and (v['ip'].rsplit('.', 1)[0] + '.') in wifi_v6_prefixes:
            v6_vlans.append(f"br-vlan{v['id']}")

    return {
        "lan_pre": pre,
        "lan_subnet": lan_subnet,
        "cur_ip": cur_ip,
        "wifi_src": wifi_src,
        "wifi_dead": wifi_dead,
        "dev_src": dev_src,
        "dev_dead": dev_dead,
        "g_wanted": g_wanted,
        "g_on": g_on,
        "g_src": g_src,
        "g_dead": g_dead,
        "bypass_macs": bypass_macs,
        "bypass_ips": bypass_ips,
        "v6_macs": v6_macs,
        "v6_vlans": v6_vlans,
        "webrtc_subnets": webrtc_subnets,
        "webrtc_devs": webrtc_devs,
    }


def compute_changed_targets(data, plan):
    """So sánh trạng thái định tuyến cũ và mới để xác định CHÍNH XÁC thiết bị/subnet nào thay đổi.
    Thiết bị không thay đổi sẽ không bị guard chặn và không bị xả conntrack!
    """
    s = data['settings']
    new_dev = {}
    for mac_raw, r in data.get('rules', {}).items():
        mac = mac_raw.upper()
        if not MAC_RE.match(mac):
            continue
        ip = plan['cur_ip'].get(mac) or r.get('ip', '')
        new_dev[mac] = (bool(r.get('use_proxy')), str(r.get('proxy_id') or ''), ip, bool(r.get('block_webrtc')))

    new_wifi = {}
    for sn, cfg in data.get('wifi_proxies', {}).items():
        if CIDR_RE.match(sn):
            pid, wr = (cfg, False) if isinstance(cfg, str) else (str(cfg.get('proxy_id') or ''), bool(cfg.get('block_webrtc')))
            new_wifi[sn] = (pid, wr)

    new_global = (bool(s.get('global_on')), str(s.get('global_proxy') or ''))
    new_opts = (
        s.get('udp_mode', 'direct'),
        tuple(s.get('direct_ips', [])),
        str(s.get('direct_ports', '')),
        bool(s.get('webrtc_all')),
    )

    first_run = PREV_STATE['global'] is None
    global_changed = first_run or (new_global != PREV_STATE['global']) or (new_opts != PREV_STATE['global_opts'])

    changed_macs = set()
    changed_ips = set()
    changed_subnets = set()

    if global_changed:
        if plan['g_wanted'] or (PREV_STATE['global'] and PREV_STATE['global'][0]):
            changed_subnets.add(plan['lan_subnet'])
        for sn in set(new_wifi) | set(PREV_STATE['wifi_routes']):
            changed_subnets.add(sn)
        for mac in set(new_dev) | set(PREV_STATE['dev_routes']):
            changed_macs.add(mac)
            for src_map in (new_dev, PREV_STATE['dev_routes']):
                ip = (src_map.get(mac) or (None, None, ''))[2]
                if IP_RE.match(ip or ''):
                    changed_ips.add(ip)
    else:
        for mac in set(new_dev) | set(PREV_STATE['dev_routes']):
            old_v = PREV_STATE['dev_routes'].get(mac)
            new_v = new_dev.get(mac)
            if old_v != new_v:
                changed_macs.add(mac)
                for v in (old_v, new_v):
                    if v and IP_RE.match(v[2] or ''):
                        changed_ips.add(v[2])
        for sn in set(new_wifi) | set(PREV_STATE['wifi_routes']):
            if PREV_STATE['wifi_routes'].get(sn) != new_wifi.get(sn):
                changed_subnets.add(sn)

    snapshot = {
        "dev_routes": new_dev,
        "wifi_routes": new_wifi,
        "global": new_global,
        "global_opts": new_opts,
    }
    return {
        "first_run": first_run,
        "global_changed": global_changed,
        "macs": changed_macs,
        "ips": changed_ips,
        "subnets": changed_subnets,
        "snapshot": snapshot,
    }


def guard_on_targeted(data, macs=None, ips=None, subnets=None, guard_global=False):
    """Bật khóa an toàn CHỈ cho các thiết bị/subnet đang chuyển đổi proxy (KHÔNG chặn các thiết bị khác!)."""
    try:
        from network.system_info import has_ipset, has_ipt_ext, lan_net

        macs = {m.upper() for m in (macs or set()) if MAC_RE.match(str(m))}
        ips = {ip for ip in (ips or set()) if IP_RE.match(str(ip))}
        subnets = {sn for sn in (subnets or set()) if CIDR_RE.match(str(sn))}
        if guard_global:
            subnets.add(f"{lan_net()[0]}.0/24")

        if not macs and not ips and not subnets:
            return False

        s = data['settings']
        use_mac = has_ipt_ext()
        dips = [n for n in s.get('direct_ips', []) if CIDR_RE.match(n)]
        dp = re.sub(r'[^0-9,:]', '', str(s.get('direct_ports', '')))
        F, V = 'iptables -w -t filter', 'ip6tables -w -t filter'
        C = [
            f"{F} -N KH_GUARD 2>/dev/null", f"{F} -F KH_GUARD",
            f"{F} -N KH_GUARD_IN 2>/dev/null", f"{F} -F KH_GUARD_IN",
            f"{V} -N KH_GUARD6 2>/dev/null", f"{V} -F KH_GUARD6",
        ]

        # Không chặn thiết bị đang đi Mạng gốc nếu guard ở mức global subnet
        if guard_global:
            cur_ip = _current_ip_map()
            for m_raw, r in data.get('rules', {}).items():
                m = m_raw.upper()
                if not MAC_RE.match(m) or r.get('use_proxy') or m in macs:
                    continue
                ip = cur_ip.get(m) or r.get('ip', '')
                if use_mac:
                    C.append(f"{F} -A KH_GUARD -m mac --mac-source {m} -j RETURN")
                    C.append(f"{F} -A KH_GUARD_IN -m mac --mac-source {m} -j RETURN")
                    C.append(f"{V} -A KH_GUARD6 -m mac --mac-source {m} -j RETURN")
                elif IP_RE.match(ip or ''):
                    C.append(f"{F} -A KH_GUARD -s {ip} -j RETURN")
                    C.append(f"{F} -A KH_GUARD_IN -s {ip} -j RETURN")

        for n in PRIVATE_NETS + tuple(dips):
            C.append(f"{F} -A KH_GUARD -d {n} -j RETURN")
        if dp:
            for pr in ('tcp', 'udp'):
                C.append(f"{F} -A KH_GUARD -p {pr} -m multiport --dports {dp} -j RETURN")
        if has_ipset():
            C.append(f"{F} -A KH_GUARD -m set --match-set khanh_direct dst -j RETURN")

        rej6 = "-j REJECT --reject-with icmp6-adm-prohibited"

        # Khóa đúng MAC đang đổi proxy
        if use_mac:
            for m in sorted(macs):
                C += [
                    f"{F} -A KH_GUARD -m mac --mac-source {m} -p tcp -j REJECT --reject-with tcp-reset",
                    f"{F} -A KH_GUARD -m mac --mac-source {m} -j DROP",
                    f"{F} -A KH_GUARD_IN -m mac --mac-source {m} -p udp --dport 53 -j REJECT --reject-with icmp-port-unreachable",
                    f"{F} -A KH_GUARD_IN -m mac --mac-source {m} -p tcp --dport 53 -j REJECT --reject-with tcp-reset",
                    f"{V} -A KH_GUARD6 -m mac --mac-source {m} {rej6}",
                ]
        else:
            for ip in sorted(ips):
                C += [
                    f"{F} -A KH_GUARD -s {ip} -p tcp -j REJECT --reject-with tcp-reset",
                    f"{F} -A KH_GUARD -s {ip} -j DROP",
                    f"{F} -A KH_GUARD_IN -s {ip} -p udp --dport 53 -j REJECT --reject-with icmp-port-unreachable",
                    f"{F} -A KH_GUARD_IN -s {ip} -p tcp --dport 53 -j REJECT --reject-with tcp-reset",
                ]

        for sn in sorted(subnets):
            C += [
                f"{F} -A KH_GUARD -s {sn} -p tcp -j REJECT --reject-with tcp-reset",
                f"{F} -A KH_GUARD -s {sn} -j DROP",
                f"{F} -A KH_GUARD_IN -s {sn} -p udp --dport 53 -j REJECT --reject-with icmp-port-unreachable",
                f"{F} -A KH_GUARD_IN -s {sn} -p tcp --dport 53 -j REJECT --reject-with tcp-reset",
            ]
        if guard_global:
            C.append(f"{V} -A KH_GUARD6 {rej6}")

        for t, hook, ch in ((F, 'FORWARD', 'KH_GUARD'), (F, 'INPUT', 'KH_GUARD_IN'), (V, 'FORWARD', 'KH_GUARD6')):
            C += [f"while {t} -D {hook} -j {ch} 2>/dev/null; do :; done", f"{t} -I {hook} 1 -j {ch}"]
        run_batch(C)
        return True
    except Exception as e:
        log(f"guard_on_targeted lỗi: {e!r}")
        return False


def guard_off():
    C = []
    for tbl, hook, ch in (
        ('iptables', 'FORWARD', 'KH_GUARD'),
        ('iptables', 'INPUT', 'KH_GUARD_IN'),
        ('ip6tables', 'FORWARD', 'KH_GUARD6'),
    ):
        C += [
            f"while {tbl} -w -t filter -D {hook} -j {ch} 2>/dev/null; do :; done",
            f"{tbl} -w -t filter -F {ch} 2>/dev/null",
        ]
    run_batch(C)


def build_conntrack_flush_cmds(changed):
    """Chỉ xả conntrack cho ĐÚNG thiết bị / subnet bị đổi định tuyến.
    KHÔNG BAO GIỜ chạy `conntrack -F` làm rớt mạng hàng loạt các thiết bị khác!
    """
    if not shutil.which('conntrack'):
        return []
    cmds = []
    flushed_ips = set()
    for ip in sorted(changed['ips']):
        if IP_RE.match(ip):
            cmds.append(f"conntrack -D -s {ip} 2>/dev/null || true")
            cmds.append(f"conntrack -D -d {ip} 2>/dev/null || true")
            flushed_ips.add(ip)

    for sn in sorted(changed['subnets']):
        if CIDR_RE.match(sn):
            cmds.append(f"conntrack -D -s {sn} 2>/dev/null || true")
            cmds.append(f"conntrack -D -d {sn} 2>/dev/null || true")
            # Xả thêm theo từng IP đang kết nối trong subnet phòng trường hợp conntrack không hỗ trợ CIDR
            pre = sn.split('.0/24')[0] + '.'
            for mac, ip in _current_ip_map().items():
                if ip.startswith(pre) and ip not in flushed_ips:
                    cmds.append(f"conntrack -D -s {ip} 2>/dev/null || true")
                    flushed_ips.add(ip)
    return cmds


def sync_iptables(data, ports, ready_pids, extra_changed_macs=None, extra_changed_ips=None, extra_changed_subnets=None):
    """Áp luật iptables/ip6tables theo kiểu hoán đổi chuỗi nguyên tử + Fail-Closed Kill-Switch
    + cập nhật bảng DNS nguyên tử + xả conntrack chọn lọc.
    """
    from network.system_info import has_ipset, has_ipt_ext, has_tproxy

    s = data['settings']
    udp_mode = s.get('udp_mode', 'direct')
    if udp_mode == 'tproxy' and not has_tproxy():
        udp_mode = 'direct'
    use_set = has_ipset()
    use_mac = has_ipt_ext()

    plan = compute_routing_plan(data, ports, ready_pids)
    changed = compute_changed_targets(data, plan)
    if extra_changed_macs:
        changed['macs'] |= {m.upper() for m in extra_changed_macs if MAC_RE.match(str(m))}
    if extra_changed_ips:
        changed['ips'] |= {ip for ip in extra_changed_ips if IP_RE.match(str(ip))}
    if extra_changed_subnets:
        changed['subnets'] |= {sn for sn in extra_changed_subnets if CIDR_RE.match(str(sn))}

    dips = [n for n in s.get('direct_ips', []) if CIDR_RE.match(n)]
    dp = re.sub(r'[^0-9,:]', '', str(s.get('direct_ports', '')))

    # 1. Cập nhật bảng DNS nguyên tử (trước khi cutover iptables)
    dns_ip = {}
    dns_mac = {}
    dns_sub = {}
    for sn, pid in plan['wifi_src']:
        dns_sub[sn.split('.0/24')[0] + '.'] = ports[pid]['dns']
    for sn in plan['wifi_dead']:
        dns_sub[sn.split('.0/24')[0] + '.'] = -1  # FAIL-CLOSED
    for mac, ip, pid in plan['dev_src']:
        dns_mac[mac] = ports[pid]['dns']
        if ip:
            dns_ip[ip] = ports[pid]['dns']
    for mac, ip in plan['dev_dead']:
        dns_mac[mac] = -1  # FAIL-CLOSED
        if ip:
            dns_ip[ip] = -1
    if plan['g_on']:
        dns_sub[plan['lan_pre'] + '.'] = ports[plan['g_src'][0][1]]['dns']
    elif plan['g_dead']:
        dns_sub[plan['lan_pre'] + '.'] = -1  # FAIL-CLOSED

    update_dns_table(
        ip_to_port=dns_ip,
        mac_to_port=dns_mac,
        subnet_to_port=dns_sub,
        bypass_ips=plan['bypass_ips'],
        bypass_macs=plan['bypass_macs'],
        direct_rules=s.get('direct_domains', []),
        use_set=use_set,
    )

    # Helper tạo điều kiện khớp theo đúng thứ tự ưu tiên:
    # 1) Wi-Fi ảo -> 2) Bypass (Mạng gốc) -> 3) Thiết bị riêng -> 4) Toàn mạng (Global)
    bypass_matches = []
    for mac in plan['bypass_macs']:
        m = _src_match(mac=mac, use_mac=use_mac)
        if m:
            bypass_matches.append(m)
    if not use_mac:
        for ip in plan['bypass_ips']:
            bypass_matches.append(f"-s {ip}")

    active_entries = []  # (match_expr, pid)
    for sn, pid in plan['wifi_src']:
        active_entries.append((f"-s {sn}", pid, 'wifi'))
    for mac, ip, pid in plan['dev_src']:
        m = _src_match(mac=mac, ip=ip, use_mac=use_mac)
        if m:
            active_entries.append((m, pid, 'dev'))
    for sn, pid in plan['g_src']:
        active_entries.append((f"-s {sn}", pid, 'global'))

    dead_entries = []  # (match_expr, kind)
    for sn in plan['wifi_dead']:
        dead_entries.append((f"-s {sn}", 'wifi'))
    for mac, ip in plan['dev_dead']:
        m = _src_match(mac=mac, ip=ip, use_mac=use_mac)
        if m:
            dead_entries.append((m, 'dev'))
    for sn in plan['g_dead']:
        dead_entries.append((f"-s {sn}", 'global'))

    # --- Xây dựng các chuỗi nguyên tử ---
    # A. mangle PREROUTING -> PROXY_MANGLE (WebRTC STUN block + UDP TPROXY)
    mangle_rules = []
    webrtc_all = bool(s.get('webrtc_all'))
    if webrtc_all:
        for bm in bypass_matches:
            mangle_rules.append(f"{bm} -j RETURN")
    # Chặn STUN/TURN cho các mục tiêu bật chặn WebRTC
    webrtc_matches = []
    for sn in plan['webrtc_subnets']:
        webrtc_matches.append(f"-s {sn}")
    for mac, ip in plan['webrtc_devs']:
        m = _src_match(mac=mac, ip=ip, use_mac=use_mac)
        if m:
            webrtc_matches.append(m)
    if webrtc_all:
        for m_expr, _, _ in active_entries:
            if m_expr not in webrtc_matches:
                webrtc_matches.append(m_expr)
        for m_expr, _ in dead_entries:
            if m_expr not in webrtc_matches:
                webrtc_matches.append(m_expr)

    for wm in webrtc_matches:
        mangle_rules.append(f"{wm} -p udp -m multiport --dports {STUN_PORTS} -j DROP")

    has_tproxy_active = (udp_mode == 'tproxy' and bool(active_entries))
    if has_tproxy_active:
        # Wi-Fi ảo ưu tiên trước bypass
        for n in PRIVATE_NETS:
            mangle_rules.append(f"-p udp -d {n} -j RETURN")
        for n in dips:
            mangle_rules.append(f"-p udp -d {n} -j RETURN")
        if dp:
            mangle_rules.append(f"-p udp -m multiport --dports {dp} -j RETURN")
        if use_set:
            mangle_rules.append("-p udp -m set --match-set khanh_direct dst -j RETURN")
        mangle_rules.append("-p udp -m multiport --dports 53,443,853 -j RETURN")
        for m_expr, pid, kind in active_entries:
            if kind == 'wifi':
                mangle_rules.append(f"{m_expr} -p udp -j TPROXY --on-port {ports[pid]['udp']} --tproxy-mark {TPROXY_MARK}")
        for bm in bypass_matches:
            mangle_rules.append(f"{bm} -j RETURN")
        for m_expr, pid, kind in active_entries:
            if kind != 'wifi':
                mangle_rules.append(f"{m_expr} -p udp -j TPROXY --on-port {ports[pid]['udp']} --tproxy-mark {TPROXY_MARK}")

    # B. nat PREROUTING -> PROXY_REDIRECT (DNS + DoT + TCP Redirect)
    nat_rules = []
    # 1) Wi-Fi ảo DNS trước
    for m_expr, pid, kind in active_entries:
        if kind != 'wifi':
            continue
        lw, ld = ports[pid]['web'], ports[pid]['dns']
        nat_rules += [
            f"{m_expr} -p tcp --dport 853 -j REDIRECT --to-ports {lw}",
            f"{m_expr} -p tcp --dport 53 -j REDIRECT --to-ports {ld}",
            f"{m_expr} -p udp --dport 53 -j REDIRECT --to-ports 5353",
        ]
    # Wi-Fi ảo fail-closed: chuyển UDP 53 về 5353 để trả SERVFAIL
    for m_expr, kind in dead_entries:
        if kind == 'wifi':
            nat_rules.append(f"{m_expr} -p udp --dport 53 -j REDIRECT --to-ports 5353")

    # 2) Bypass (Mạng gốc trên LAN chính)
    for bm in bypass_matches:
        nat_rules.append(f"{bm} -j RETURN")

    # 3) Thiết bị riêng & Toàn mạng DNS
    for m_expr, pid, kind in active_entries:
        if kind == 'wifi':
            continue
        lw, ld = ports[pid]['web'], ports[pid]['dns']
        nat_rules += [
            f"{m_expr} -p tcp --dport 853 -j REDIRECT --to-ports {lw}",
            f"{m_expr} -p tcp --dport 53 -j REDIRECT --to-ports {ld}",
            f"{m_expr} -p udp --dport 53 -j REDIRECT --to-ports 5353",
        ]
    for m_expr, kind in dead_entries:
        if kind != 'wifi':
            nat_rules.append(f"{m_expr} -p udp --dport 53 -j REDIRECT --to-ports 5353")

    # Loại trừ mạng nội bộ & direct rules cho TCP
    for n in PRIVATE_NETS:
        nat_rules.append(f"-d {n} -j RETURN")
    for n in dips:
        nat_rules.append(f"-d {n} -j RETURN")
    if dp:
        nat_rules.append(f"-p tcp -m multiport --dports {dp} -j RETURN")
    if use_set:
        nat_rules.append("-m set --match-set khanh_direct dst -j RETURN")

    # Chuyển hướng TCP theo đúng thứ tự: wifi -> dev -> global (bypass đã RETURN ở trên!)
    for m_expr, pid, kind in active_entries:
        if kind == 'wifi':
            nat_rules.append(f"{m_expr} -p tcp -j REDIRECT --to-ports {ports[pid]['web']}")
    for m_expr, pid, kind in active_entries:
        if kind == 'dev':
            nat_rules.append(f"{m_expr} -p tcp -j REDIRECT --to-ports {ports[pid]['web']}")
    for m_expr, pid, kind in active_entries:
        if kind == 'global':
            nat_rules.append(f"{m_expr} -p tcp -j REDIRECT --to-ports {ports[pid]['web']}")

    # C. filter FORWARD -> PROXY_QUIC_BLOCK (QUIC/DoQ block + PERMANENT FAIL-CLOSED KILL-SWITCH!)
    #    Nhớ: Mọi gói TCP/TPROXY đi đúng qua Xray đều vào INPUT, KHÔNG BAO GIỜ vào FORWARD.
    #    Vì vậy chặn TCP của thiết bị qua proxy trong FORWARD là chốt chặn chống rò IP 100%,
    #    đồng thời cắt ngay lập tức các kết nối trực tiếp cũ (ESTABLISHED) khi vừa chuyển sang proxy!
    fwd_rules = [
        f"-d {FAKE_NET} -p tcp -j REJECT --reject-with tcp-reset",
        f"-d {FAKE_NET} -p udp -j REJECT --reject-with icmp-port-unreachable",
        f"-d {FAKE_NET} -j REJECT --reject-with icmp-host-unreachable",
    ]
    # Cho phép gói phản hồi của các luật Port Forward đã khai báo
    for pf in data.get('forwards', []):
        if IP_RE.match(str(pf.get('ip', ''))) and str(pf.get('port', '')).isdigit() and pf.get('proto') in ('tcp', 'udp', 'both'):
            for pr in (('tcp', 'udp') if pf['proto'] == 'both' else (pf['proto'],)):
                fwd_rules.append(f"-s {pf['ip']} -p {pr} --sport {pf['port']} -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN")

    for n in PRIVATE_NETS + tuple(dips):
        fwd_rules.append(f"-d {n} -j RETURN")
    if dp:
        for pr in ('tcp', 'udp'):
            fwd_rules.append(f"-p {pr} -m multiport --dports {dp} -j RETURN")
    if use_set:
        fwd_rules.append("-m set --match-set khanh_direct dst -j RETURN")

    rej_udp = "-j REJECT --reject-with icmp-port-unreachable"
    rej_tcp = "-j REJECT --reject-with tcp-reset"

    def _add_active_killswitch(m_expr):
        # 1. Cắt mọi kết nối TCP đi thẳng WAN (chống rò kết nối ESTABLISHED cũ + chống rò khi NAT trượt)
        fwd_rules.append(f"{m_expr} -p tcp {rej_tcp}")
        # 2. Chặn DNS UDP 53, QUIC 443, DoQ 853 ra WAN
        fwd_rules.append(f"{m_expr} -p udp --dport 53 {rej_udp}")
        fwd_rules.append(f"{m_expr} -p udp --dport 443 {rej_udp}")
        fwd_rules.append(f"{m_expr} -p udp --dport 853 {rej_udp}")
        # 3. Nếu UDP qua TPROXY hoặc Chặn UDP: chặn mọi UDP lọt ra FORWARD
        if udp_mode in ('tproxy', 'block'):
            fwd_rules.append(f"{m_expr} -p udp {rej_udp}")
        elif webrtc_all or m_expr in webrtc_matches:
            fwd_rules.append(f"{m_expr} -p udp -m multiport --dports {STUN_PORTS} -j DROP")

    def _add_dead_killswitch(m_expr):
        # FAIL-CLOSED tuyệt đối: proxy chết/thiếu -> chặn TOÀN BỘ lưu lượng ra WAN!
        fwd_rules.append(f"{m_expr} -p tcp {rej_tcp}")
        fwd_rules.append(f"{m_expr} -j DROP")

    # Thứ tự trong FORWARD: wifi -> bypass -> dev -> global
    for m_expr, _, kind in active_entries:
        if kind == 'wifi':
            _add_active_killswitch(m_expr)
    for m_expr, kind in dead_entries:
        if kind == 'wifi':
            _add_dead_killswitch(m_expr)
    for bm in bypass_matches:
        fwd_rules.append(f"{bm} -j RETURN")
    for m_expr, _, kind in active_entries:
        if kind == 'dev':
            _add_active_killswitch(m_expr)
    for m_expr, kind in dead_entries:
        if kind == 'dev':
            _add_dead_killswitch(m_expr)
    for m_expr, _, kind in active_entries:
        if kind == 'global':
            _add_active_killswitch(m_expr)
    for m_expr, kind in dead_entries:
        if kind == 'global':
            _add_dead_killswitch(m_expr)

    # D. filter INPUT -> PROXY_KILL_IN (Chặn thiết bị fail-closed gửi DNS TCP/UDP trực tiếp vào dnsmasq)
    in_rules = []
    for m_expr, kind in dead_entries:
        if kind == 'wifi':
            in_rules += [
                f"{m_expr} -p tcp --dport 53 {rej_tcp}",
                f"{m_expr} -p udp --dport 53 {rej_udp}",
            ]
    for bm in bypass_matches:
        in_rules.append(f"{bm} -j RETURN")
    for m_expr, kind in dead_entries:
        if kind != 'wifi':
            in_rules += [
                f"{m_expr} -p tcp --dport 53 {rej_tcp}",
                f"{m_expr} -p udp --dport 53 {rej_udp}",
            ]

    # E. ip6tables FORWARD & INPUT -> PROXY_V6, PROXY_V6_IN (Chống rò IPv6 tuyệt đối!)
    rej6 = "-j REJECT --reject-with icmp6-adm-prohibited"
    v6_fwd_rules = []
    v6_in_rules = []
    for br in plan['v6_vlans']:
        v6_fwd_rules.append(f"-i {br} {rej6}")
        v6_in_rules.append(f"-i {br} -p udp --dport 53 {rej6}")
        v6_in_rules.append(f"-i {br} -p tcp --dport 53 {rej6}")
    for mac in plan['bypass_macs']:
        v6_fwd_rules.append(f"-m mac --mac-source {mac} -j RETURN")
        v6_in_rules.append(f"-m mac --mac-source {mac} -j RETURN")
    for mac in plan['v6_macs']:
        v6_fwd_rules.append(f"-m mac --mac-source {mac} {rej6}")
        v6_in_rules.append(f"-m mac --mac-source {mac} -p udp --dport 53 {rej6}")
        v6_in_rules.append(f"-m mac --mac-source {mac} -p tcp --dport 53 {rej6}")
    if plan['g_wanted']:
        v6_fwd_rules.append(rej6)
        v6_in_rules.append(f"-p udp --dport 53 {rej6}")
        v6_in_rules.append(f"-p tcp --dport 53 {rej6}")

    # Lắp ghép toàn bộ lệnh batch
    C = []
    for old in ('WEBRTC_BLOCK',):
        C += [
            f"iptables -w -D FORWARD -j {old} 2>/dev/null || true",
            f"iptables -w -F {old} 2>/dev/null || true",
            f"iptables -w -X {old} 2>/dev/null || true",
        ]
    for old in ('PROXY_V6_BLOCK', 'PROXY_V6_FWD'):
        C += [
            f"while ip6tables -w -D FORWARD -j {old} 2>/dev/null; do :; done",
            f"while ip6tables -w -D INPUT -j {old} 2>/dev/null; do :; done",
            f"ip6tables -w -F {old} 2>/dev/null || true",
            f"ip6tables -w -X {old} 2>/dev/null || true",
        ]
    if use_set:
        C.append("ipset create khanh_direct hash:ip timeout 3600 -exist")

    # TPROXY ip rule/route
    C.append(f"while ip rule del fwmark {TPROXY_MARK} lookup {TPROXY_TABLE} 2>/dev/null; do :; done")
    if has_tproxy_active:
        C += [
            f"ip rule add fwmark {TPROXY_MARK} lookup {TPROXY_TABLE}",
            f"ip route replace local 0.0.0.0/0 dev lo table {TPROXY_TABLE}",
        ]

    # Hoán đổi nguyên tử các chuỗi (KHÔNG có khoảng hở!)
    C += atomic_chain_cmds('mangle', 'PROXY_MANGLE', 'PREROUTING', mangle_rules)
    # Tối ưu MTU/MSS cho đường truyền 4G MBIM/PPPoE giúp tránh phân mảnh gói TCP/TLS gây giật & tăng ping
    C += atomic_chain_cmds('mangle', 'PROXY_MSS', 'FORWARD', ['-p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu'])
    C += atomic_chain_cmds('nat', 'PROXY_REDIRECT', 'PREROUTING', nat_rules)
    C += atomic_chain_cmds('filter', 'PROXY_QUIC_BLOCK', 'FORWARD', fwd_rules)
    C += atomic_chain_cmds('filter', 'PROXY_KILL_IN', 'INPUT', in_rules)
    C += atomic_chain_cmds('filter', 'PROXY_V6', 'FORWARD', v6_fwd_rules, v6=True)
    C += atomic_chain_cmds('filter', 'PROXY_V6_IN', 'INPUT', v6_in_rules, v6=True)

    # Xả conntrack CHỌN LỌC chỉ cho thiết bị/subnet vừa thay đổi
    C += build_conntrack_flush_cmds(changed)

    run_batch(C)
    PREV_STATE.update(changed['snapshot'])
    return plan, changed


# ---- Lịch chặn, Cô lập thiết bị, Chặn SSH ngoài Tailscale, Port Forward ----

def router_now():
    """(thứ trong tuần 0=Thứ 2, số phút trong ngày) theo múi giờ của router."""
    m = re.match(r'^(\d) (\d+) (\d+)$', run_cmd("date '+%u %H %M'"))
    if m:
        return int(m[1]) - 1, int(m[2]) * 60 + int(m[3])
    t = time.localtime()
    return t.tm_wday, t.tm_hour * 60 + t.tm_min


def _hm(s):
    h, m = str(s).split(':')
    return int(h) * 60 + int(m)


def sched_compute(d):
    act, wd, mins = set(), None, None
    for mac, m in d.get('devices', {}).items():
        sc = m.get('sched') or {}
        if not sc.get('on'):
            continue
        if wd is None:
            wd, mins = router_now()
        try:
            s, e = _hm(sc['start']), _hm(sc['end'])
        except Exception:
            continue
        days = {int(x) for x in sc.get('days', []) if str(x).isdigit()}
        if s < e:
            hit = wd in days and s <= mins < e
        else:
            hit = (wd in days and mins >= s) or (((wd - 1) % 7) in days and mins < e)
        if hit:
            act.add(mac.upper())
    return act


def iso_targets(d):
    from network.system_info import all_seen_devices, get_leases
    cur = {c['mac']: c['ip'] for c in all_seen_devices()}
    macs, ips = [], []
    for mac, m in d.get('devices', {}).items():
        if not m.get('isolate') or not MAC_RE.match(mac):
            continue
        macs.append(mac.lower())
        ip = cur.get(mac.upper()) or d['rules'].get(mac, {}).get('ip', '')
        if not IP_RE.match(ip or ''):
            ip = next((l.get('ip', '') for l in get_leases() if l.get('mac', '').upper() == mac.upper()), '')
        if IP_RE.match(ip or ''):
            ips.append(ip)
    return macs, ips


def sync_extra():
    global SCHED_ACTIVE, ISO_SIG, QUOTA_ACTIVE
    from network.system_info import bridge_macs, has_bridge_iso, wan_devs
    from network.tailscale import dropbear_ports, ssh_block_wanted
    from network.usage import quota_compute

    d, wds = load_proxy_data(), wan_devs()
    SCHED_ACTIVE = sched_compute(d)
    QUOTA_ACTIVE = quota_compute(d)
    blk = [m for m in sorted(set(d['blocked']) | SCHED_ACTIVE | QUOTA_ACTIVE) if MAC_RE.match(m)]
    iso_macs, iso_ips = iso_targets(d)
    ISO_SIG = json.dumps([sorted(iso_macs), sorted(iso_ips)])

    C = []
    pf_fwd, pf_dnat = [], []
    for f in d['forwards']:
        if not (
            IP_RE.match(str(f.get('ip', '')))
            and str(f.get('ext', '')).isdigit()
            and str(f.get('port', '')).isdigit()
            and f.get('proto') in ('tcp', 'udp', 'both')
        ):
            continue
        for pr in (('tcp', 'udp') if f['proto'] == 'both' else (f['proto'],)):
            for wd in (wds or ['']):
                iface = f"-i {shlex.quote(wd)} " if wd else ""
                pf_dnat.append(f"{iface}-p {pr} --dport {f['ext']} -j DNAT --to-destination {f['ip']}:{f['port']}")
            pf_fwd.append(f"-p {pr} -d {f['ip']} --dport {f['port']} -j ACCEPT")

    dev_blk, dev_blk_in = [], []
    for m in blk:
        dev_blk.append(f"-m mac --mac-source {m} -j DROP")
        dev_blk_in.append(f"-m mac --mac-source {m} -p tcp --dport 10000:19999 -j DROP")
        dev_blk_in.append(f"-m mac --mac-source {m} -p udp --dport 20000:29999 -j DROP")

    dev_iso = []
    for wd in wds:
        q = shlex.quote(wd)
        dev_iso += [f"-i {q} -j RETURN", f"-o {q} -j RETURN"]
    for ip in iso_ips:
        for n in ISO_NETS:
            dev_iso += [f"-s {ip} -d {n} -j DROP", f"-d {ip} -s {n} -j DROP"]

    ssh_rules = []
    if ssh_block_wanted():
        sports = dropbear_ports()
        ssh_rules += ["-i lo -j RETURN", "-i tailscale+ -j RETURN"]
        for sp in sports:
            ssh_rules.append(f"-p tcp --dport {sp} -j DROP")

    C += atomic_chain_cmds('filter', 'PF_FWD', 'FORWARD', pf_fwd)
    C += atomic_chain_cmds('nat', 'PF_DNAT', 'PREROUTING', pf_dnat)
    C += atomic_chain_cmds('filter', 'DEV_BLOCK', 'FORWARD', dev_blk)
    C += atomic_chain_cmds('filter', 'DEV_BLOCK_IN', 'INPUT', dev_blk_in)
    C += atomic_chain_cmds('filter', 'DEV_ISOLATE', 'FORWARD', dev_iso)
    C += atomic_chain_cmds('filter', 'BLOCK_SSH', 'INPUT', ssh_rules)
    C += atomic_chain_cmds('filter', 'BLOCK_SSH6', 'INPUT', ssh_rules, v6=True)
    C += atomic_chain_cmds('filter', 'KH_TS', 'INPUT', ["-i tailscale0 -j ACCEPT"])
    C += atomic_chain_cmds('filter', 'KH_TS6', 'INPUT', ["-i tailscale0 -j ACCEPT"], v6=True)

    if iso_macs and has_bridge_iso():
        gws, ms = ', '.join(bridge_macs()), ', '.join(iso_macs)
        C.append("nft delete table bridge khanh_iso 2>/dev/null || true")
        if gws:
            C += [
                "nft add table bridge khanh_iso",
                "nft 'add chain bridge khanh_iso forward { type filter hook forward priority -200; policy accept; }'",
                f"nft 'add rule bridge khanh_iso forward ether saddr {{ {ms} }} ether daddr != {{ {gws} }} meta pkttype unicast drop'",
                f"nft 'add rule bridge khanh_iso forward ether daddr {{ {ms} }} ether saddr != {{ {gws} }} meta pkttype unicast drop'",
            ]
    elif shutil.which('nft'):
        C.append("nft delete table bridge khanh_iso 2>/dev/null || true")

    run_batch(C)


# ---- Đếm lưu lượng & số kết nối ----

def acct_read(chain, col):
    out = run_cmd(f"iptables -w -t mangle -nvxL {chain} 2>/dev/null")
    res = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) >= 9 and f[0].isdigit() and f[1].isdigit():
            res[f[col]] = int(f[1])
    return res, bool(out)


def acct_cycle():
    from network.system_info import all_seen_devices
    ips = sorted({c['ip'] for c in all_seen_devices() if IP_RE.match(c['ip'])})[:512]
    up, ok1 = acct_read('KH_UP', 7)
    dn, ok2 = acct_read('KH_DN', 8)
    C = []
    if not (ok1 and ok2):
        C += ["iptables -w -t mangle -N KH_UP 2>/dev/null", "iptables -w -t mangle -N KH_DN 2>/dev/null"]
    first = run_cmd("iptables -w -t mangle -S PREROUTING 2>/dev/null").splitlines()
    if not (len(first) > 1 and first[1].endswith('-j KH_UP')):
        C += [
            "while iptables -w -t mangle -D PREROUTING -j KH_UP 2>/dev/null; do :; done",
            "iptables -w -t mangle -I PREROUTING 1 -j KH_UP",
        ]
    C.append("iptables -w -t mangle -C POSTROUTING -j KH_DN 2>/dev/null || iptables -w -t mangle -I POSTROUTING 1 -j KH_DN")
    for ip in ips:
        if ip not in up:
            C.append(f"iptables -w -t mangle -A KH_UP -s {ip} -j RETURN")
        if ip not in dn:
            C.append(f"iptables -w -t mangle -A KH_DN -d {ip} -j RETURN")
    run_batch(C)
    now = time.time()
    dt = now - ACCT['t'] if ACCT['t'] else 0
    for ip in set(up) | set(dn):
        rx, tx = dn.get(ip, 0), up.get(ip, 0)
        po = ACCT['d'].get(ip)
        if po and dt > 0:
            rxs, txs = max(0, (rx - po[0]) / dt), max(0, (tx - po[1]) / dt)
        else:
            rxs = txs = 0
        ACCT['d'][ip] = (rx, tx, rxs, txs)
    ACCT['t'] = now


def conn_counts():
    now = time.time()
    if now - CT['t'] < 5:
        return CT['v']
    v = {}
    try:
        with open('/proc/net/nf_conntrack') as f:
            for line in f:
                m = re.search(r'src=(\d+\.\d+\.\d+\.\d+)', line)
                if m:
                    v[m.group(1)] = v.get(m.group(1), 0) + 1
    except Exception:
        pass
    CT.update(t=now, v=v)
    return v
