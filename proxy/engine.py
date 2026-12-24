"""Bộ điều phối định tuyến Proxy/VPN (Orchestrator).

Đảm bảo trình tự chuyển proxy AN TOÀN TUYỆT ĐỐI:
1. Bật KH_GUARD CHỈ cho thiết bị/subnet đang đổi (các thiết bị khác hoàn toàn không bị ảnh hưởng).
2. Khởi động tiến trình Xray cho proxy mới (các tiến trình Xray của proxy khác GIỮ NGUYÊN!).
3. Hoán đổi chuỗi iptables/ip6tables nguyên tử + bật Fail-Closed Kill-Switch cho mọi proxy lỗi/thiếu
   + cập nhật bảng DNS nguyên tử + xả conntrack chọn lọc chỉ cho thiết bị vừa đổi.
4. Dừng các tiến trình Xray cũ không còn ai dùng + xóa cache DNS chỉ của các cổng đã dừng/khởi động lại.
5. Gỡ KH_GUARD tạm thời (riêng thiết bị có proxy chết vẫn bị giữ kín bởi PROXY_KILLSWITCH vĩnh viễn!).
"""

import re
import threading

from core.config import APPLY_LOCK, CIDR_RE, DOM_RE, IP_RE
from core.shell import bad, good
from core.store import get_proxy_ports, load_proxy_data, save_proxy_data, valid_proxy
from proxy.dns_proxy import invalidate_dns_cache
from proxy.firewall import guard_off, guard_on_targeted, sync_extra, sync_iptables
from proxy.parser import make_link, merge_sub, parse_bulk, parse_link, parse_sub, tcp_all
from proxy.xray_mgr import cleanup_unused_proxies, get_last_errors, prepare_proxies

VPN_STATE = {"since": 0.0}


def vpn_uptime_sec():
    from proxy.xray_mgr import any_xray_running
    if not any_xray_running():
        VPN_STATE['since'] = 0.0
        return 0
    if not VPN_STATE['since']:
        VPN_STATE['since'] = time.time()
    return max(0, int(time.time() - VPN_STATE['since']))


def used_ids(d):
    s, ids = d['settings'], set()
    for r in d['rules'].values():
        if r.get('use_proxy') and r.get('proxy_id'):
            ids.add(r['proxy_id'])
    for v in d['wifi_proxies'].values():
        pid = v if isinstance(v, str) else v.get('proxy_id')
        if pid:
            ids.add(pid)
    if s.get('global_on') and s.get('global_proxy'):
        ids.add(s['global_proxy'])
    return ids & {p['id'] for p in d['proxies']}


def apply_all(force=False, changed_macs=None, changed_ips=None, changed_subnets=None, guard_global=False, include_extra=True):
    """Áp dụng cấu hình Proxy/VPN & Firewall.

    - Khi chuyển proxy cho 1 thiết bị: truyền `changed_macs={mac}, changed_ips={ip}`
      -> chỉ khóa tạm thiết bị đó, chỉ khởi động Xray của proxy mới, không đụng thiết bị khác!
    - Khi thay đổi toàn cục hoặc `force=True`: cập nhật đầy đủ an toàn.
    """
    from network.system_info import has_tproxy

    with APPLY_LOCK:
        data = load_proxy_data()
        ports = get_proxy_ports(data)
        desired = used_ids(data)
        s = data['settings']
        use_tproxy = (s.get('udp_mode') == 'tproxy') and has_tproxy()

        is_targeted = bool(changed_macs or changed_ips or changed_subnets) and not force and not guard_global
        guarded = False
        try:
            if is_targeted:
                guarded = guard_on_targeted(
                    data, macs=changed_macs, ips=changed_ips, subnets=changed_subnets, guard_global=False
                )
            elif force or guard_global:
                # Khóa mọi nguồn proxied chỉ khi reload toàn cục
                all_macs = {m for m, r in data.get('rules', {}).items() if r.get('use_proxy')}
                all_subs = {
                    sn for sn, v in data.get('wifi_proxies', {}).items()
                    if (v if isinstance(v, str) else v.get('proxy_id'))
                }
                guarded = guard_on_targeted(
                    data, macs=all_macs, subnets=all_subs, guard_global=bool(s.get('global_on'))
                )

            # 1. Đảm bảo Xray của các proxy cần dùng đang chạy (GIỮ NGUYÊN proxy không đổi!)
            ready_pids, failed_pids, restarted_dns = prepare_proxies(
                data, ports, desired, use_tproxy=use_tproxy, force=force
            )

            # 2. Hoán đổi chuỗi iptables/ip6tables nguyên tử + cập nhật bảng DNS + xả conntrack chọn lọc
            plan, changed = sync_iptables(
                data, ports, ready_pids,
                extra_changed_macs=changed_macs,
                extra_changed_ips=changed_ips,
                extra_changed_subnets=changed_subnets,
            )

            # 3. Dừng các tiến trình Xray không còn ai dùng (sau khi iptables đã cutover xong!)
            stopped_dns = cleanup_unused_proxies(desired)

            # 4. Chỉ xóa cache DNS của các cổng proxy vừa khởi động lại hoặc dừng
            dirty_dns_ports = restarted_dns | stopped_dns
            if force:
                invalidate_dns_cache(None)
            elif dirty_dns_ports:
                invalidate_dns_cache(dirty_dns_ports)

            if include_extra:
                sync_extra()

            if ready_pids:
                if not VPN_STATE['since']:
                    VPN_STATE['since'] = time.time()
            else:
                VPN_STATE['since'] = 0.0

            return {
                "ready_pids": ready_pids,
                "failed_pids": failed_pids,
                "plan": plan,
            }
        finally:
            if guarded:
                guard_off()


def reapply_later(delay=20):
    """Nạp lại luật proxy sau khi mạng / firewall khởi động lại."""
    t = threading.Timer(delay, lambda: apply_all(force=False))
    t.daemon = True
    t.start()


def add_proxies(items):
    d = load_proxy_data()
    base = int(time.time() * 1000)
    for i, p in enumerate(items):
        d['proxies'].append({"id": str(base + i), **p})
    save_proxy_data(d)
    # Chỉ thêm proxy vào kho (chưa gán cho thiết bị nào) -> không cần restart bất kỳ Xray nào!
    return len(items)


def drop_proxies(pd, ids):
    """Xóa proxy khỏi kho theo nguyên tắc FAIL-CLOSED (KHÔNG tự mở Mạng gốc làm lộ IP thật!).

    - Thiết bị đang dùng proxy bị xóa sẽ giữ `use_proxy=True, proxy_id=''` -> bị PROXY_KILLSWITCH
      khóa an toàn cho đến khi người dùng chọn proxy mới hoặc chủ động chuyển sang Mạng gốc.
    - Trả về số thiết bị / Wi-Fi / chế độ toàn mạng đang bị khóa an toàn.
    """
    affected_macs = set()
    affected_subnets = set()
    affected_global = False

    pd['proxies'] = [p for p in pd['proxies'] if p['id'] not in ids]
    for mac, r in pd['rules'].items():
        if r.get('proxy_id') in ids:
            # FAIL-CLOSED: giữ use_proxy=True, xóa proxy_id -> firewall sẽ khóa WAN của thiết bị này!
            r['proxy_id'] = ''
            if r.get('use_proxy'):
                affected_macs.add(mac)
    for sn, v in list(pd.get('wifi_proxies', {}).items()):
        if isinstance(v, str) and v in ids:
            pd['wifi_proxies'][sn] = {"proxy_id": "__MISSING__", "block_webrtc": False}
            affected_subnets.add(sn)
        elif isinstance(v, dict) and v.get('proxy_id') in ids:
            v['proxy_id'] = "__MISSING__"
            affected_subnets.add(sn)
    s = pd['settings']
    s['failover'] = [i for i in s['failover'] if i not in ids]
    if s.get('global_proxy') in ids:
        s['global_proxy'] = ''
        if s.get('global_on'):
            affected_global = True
    return affected_macs, affected_subnets, affected_global


# ---- Các action handler cho Proxy / Sub / Settings / Device Rule ----

import time  # noqa: E402


def act_proxy_save(d):
    if not valid_proxy(d):
        return bad("Thông tin proxy không hợp lệ")
    pd = load_proxy_data()
    keys = (
        'name', 'type', 'ip', 'port', 'user', 'pass', 'uuid', 'alterId', 'network', 'security',
        'sni', 'path', 'host', 'scy', 'fp', 'alpn', 'flow', 'pbk', 'sid', 'spx', 'insecure',
    )
    item = {k: str(d.get(k, '')) for k in keys if k in d}
    item['type'] = item['type'].lower()
    if d.get('id'):
        pid = d['id']
        p = next((x for x in pd['proxies'] if x['id'] == pid), None)
        if not p:
            return bad("Không tìm thấy cấu hình")
        p.update(item)
        save_proxy_data(pd)
        # Chỉ áp dụng nếu proxy này đang thực sự được sử dụng (tự cô lập đúng proxy đó!)
        if pid in used_ids(pd):
            affected_macs = {m for m, r in pd['rules'].items() if r.get('use_proxy') and r.get('proxy_id') == pid}
            affected_subs = {
                sn for sn, v in pd['wifi_proxies'].items()
                if (v if isinstance(v, str) else v.get('proxy_id')) == pid
            }
            is_glob = bool(pd['settings'].get('global_on') and pd['settings'].get('global_proxy') == pid)
            apply_all(
                changed_macs=affected_macs,
                changed_subnets=affected_subs,
                guard_global=is_glob,
                include_extra=False,
            )
        return good("Đã cập nhật cấu hình")
    add_proxies([item])
    return good("Đã thêm mới")


def act_proxy_del(d):
    pid = d.get('id')
    pd = load_proxy_data()
    macs, subs, glob = drop_proxies(pd, {pid})
    save_proxy_data(pd)
    if macs or subs or glob:
        apply_all(changed_macs=macs, changed_subnets=subs, guard_global=glob, include_extra=False)
        n = len(macs) + len(subs) + (1 if glob else 0)
        return good(f"Đã xóa proxy. {n} mục đang dùng proxy này được khóa an toàn để tránh lộ IP gốc — hãy gán proxy mới hoặc chọn Mạng gốc.")
    return good("Đã xóa")


def act_proxy_links(d):
    items = []
    for line in str(d.get('text', '')).splitlines():
        try:
            it = parse_link(line)
        except Exception:
            it = None
        if it and valid_proxy(it):
            items.append(it)
    if not items:
        return bad("Không có link vmess:// hoặc vless:// hợp lệ")
    return good(f"Đã nhập {add_proxies(items)} server")


def act_proxy_link(d):
    p = next((x for x in load_proxy_data()['proxies'] if x['id'] == d.get('id')), None)
    return {"ok": True, "link": make_link(p)} if p else bad("Không tìm thấy cấu hình")


def act_proxy_bulk(d):
    items = parse_bulk(d.get('text', ''))
    if not items:
        return bad("Không có proxy hợp lệ nào")
    return good(f"Đã nhập {add_proxies(items)} proxy")


def act_proxy_fo(d):
    pd = load_proxy_data()
    fo = pd['settings']['failover']
    i = d.get('id')
    if not any(p['id'] == i for p in pd['proxies']):
        return bad("Không tìm thấy cấu hình")
    fo.remove(i) if i in fo else fo.append(i)
    save_proxy_data(pd)
    return good("Đã cập nhật danh sách dự phòng")


def act_proxy_clean(d):
    pd = load_proxy_data()
    dead = {p['id'] for p in pd['proxies'] if p.get('status') == 'Die' or p.get('tcp') == -1}
    macs, subs, glob = drop_proxies(pd, dead)
    save_proxy_data(pd)
    if macs or subs or glob:
        apply_all(changed_macs=macs, changed_subnets=subs, guard_global=glob, include_extra=False)
        return good(f"Đã xóa {len(dead)} server chết (các thiết bị đang dùng server chết được khóa an toàn chống lộ IP)")
    return good(f"Đã xóa {len(dead)} server chết")


def act_proxy_export(d):
    pd = load_proxy_data()
    lines = [make_link(p) for p in pd['proxies']]
    return {"ok": True, "text": '\n'.join(lines), "count": len(lines)}


def act_tcp_all(d):
    r = tcp_all(allow_relay=True)
    ps = r['proxies']
    alive = [p for p in ps if p.get('tcp', -1) >= 0]
    via_relay = [p for p in alive if p.get('tcp_via')]
    direct = len(alive) - len(via_relay)
    if via_relay:
        rnames = sorted({p['tcp_via'] for p in via_relay})
        return good(f"TCP: {len(alive)}/{len(ps)} server phản hồi ({direct} trực tiếp, {len(via_relay)} qua relay {', '.join(rnames[:2])})")
    return good(f"TCP: {len(alive)}/{len(ps)} server phản hồi")


def act_settings(d):
    from network.system_info import has_tproxy

    pd = load_proxy_data()
    s = pd['settings']
    gp = str(d.get('global_proxy') or '')
    if gp and not any(p['id'] == gp for p in pd['proxies']):
        return bad("Proxy chính không tồn tại")
    if d.get('global_on') and not gp:
        return bad("Hãy chọn proxy chính cho chế độ toàn mạng")
    dm, dc = d.get('dns_mode', 'exit'), str(d.get('dns_custom') or '1.1.1.1').strip()
    if dm not in ('exit', 'custom'):
        return bad("Chế độ DNS không hợp lệ")
    if dm == 'custom' and not IP_RE.match(dc):
        return bad("DNS cố định phải là địa chỉ IPv4")
    um = d.get('udp_mode', 'direct')
    if um not in ('direct', 'tproxy', 'block'):
        return bad("Chế độ UDP không hợp lệ")
    if um == 'tproxy' and not has_tproxy():
        return bad("Thiết bị chưa hỗ trợ chế độ UDP qua proxy (hãy chọn UDP đi thẳng hoặc Chặn toàn bộ UDP)")
    bd = [x.strip() for x in str(d.get('block_domains', '')).replace(',', '\n').splitlines() if x.strip()]
    if not all(DOM_RE.match(x) for x in bd):
        return bad("Tên miền chặn chứa ký tự không hợp lệ")
    try:
        hm = max(1, min(120, int(d.get('health_min') or 5)))
    except Exception:
        hm = 5
    ln = lambda k, rx: [x.strip() for x in str(d.get(k, '')).replace(',', '\n').splitlines() if rx.match(x.strip())][:500]
    anti_dns = bool(d.get('anti_dns_leak', s.get('anti_dns_leak', True)))
    anti_ip = bool(d.get('anti_ip_leak', s.get('anti_ip_leak', True)))
    if anti_dns:
        dm = 'exit'
    # VPN toàn hệ thống: xóa mọi quy tắc gán riêng thiết bị để mọi máy đi đồng bộ qua VPN
    pd['rules'] = {}
    s.update(
        global_on=bool(d.get('global_on')),
        global_proxy=gp,
        dns_mode=dm,
        dns_custom=dc,
        anti_dns_leak=anti_dns,
        anti_ip_leak=anti_ip,
        webrtc_all=bool(d.get('webrtc_all', True)) or anti_ip,
        block_domains=bd[:500],
        health_min=hm,
        direct_domains=ln('direct_domains', DOM_RE),
        direct_ips=ln('direct_ips', CIDR_RE),
        direct_ports=re.sub(r'[^0-9,:]', '', str(d.get('direct_ports', ''))),
        udp_mode=um,
        mux=bool(d.get('mux')),
    )
    save_proxy_data(pd)
    res = apply_all(guard_global=True)
    if gp and gp in res.get('failed_pids', set()):
        detail = get_last_errors().get(gp, '')
        return bad("Đã lưu nhưng VPN không khởi động được — kết nối đã được khóa chống lộ IP gốc" + (f" ({detail})" if detail else ""))
    return good("Đã lưu & áp dụng cấu hình VPN toàn hệ thống")


def act_vpn_toggle(d):
    """Bật / Ngắt nhanh VPN toàn hệ thống từ Trang chủ."""
    pd = load_proxy_data()
    s = pd['settings']
    want_on = bool(d.get('on'))
    if want_on:
        pid = str(d.get('proxy_id') or s.get('global_proxy') or '')
        if not pid or not any(p['id'] == pid for p in pd['proxies']):
            # Tự chọn máy chủ Live đầu tiên (hoặc máy chủ đầu tiên trong kho)
            live = [p for p in pd['proxies'] if p.get('status') == 'Live']
            pick = live[0] if live else (pd['proxies'][0] if pd['proxies'] else None)
            if not pick:
                return bad("Chưa có máy chủ VPN nào — hãy vào mục VPN để thêm link hoặc Link Sub")
            pid = pick['id']
        s['global_proxy'] = pid
        s['global_on'] = True
    else:
        s['global_on'] = False
    pd['rules'] = {}
    save_proxy_data(pd)
    res = apply_all(guard_global=True)
    if want_on and s['global_proxy'] in res.get('failed_pids', set()):
        detail = get_last_errors().get(s['global_proxy'], '')
        return bad("VPN không khởi động được — đã bật khóa chống lộ IP gốc" + (f" ({detail})" if detail else ""))
    return good("Đã bật VPN toàn hệ thống" if want_on else "Đã ngắt kết nối VPN")


def act_rule(d):
    """Đổi proxy/VPN cho RIÊNG 1 thiết bị — xử lý đồng bộ, cô lập 100%, không ảnh hưởng thiết bị khác."""
    from core.config import MAC_RE

    mac, ip = str(d.get('mac', '')).upper(), str(d.get('ip', ''))
    if not (MAC_RE.match(mac) and IP_RE.match(ip)):
        return bad("Dữ liệu không hợp lệ")
    pd = load_proxy_data()
    up = bool(d.get('use_proxy'))
    pid = str(d.get('proxy_id', '')) if up else ''
    if up and not any(p['id'] == pid for p in pd['proxies']):
        return bad('Hãy chọn proxy / VPN khi chọn "Qua proxy"')
    old = pd['rules'].get(mac, {})
    old_ip = old.get('ip', '')
    pd['rules'][mac] = {
        "ip": ip,
        "use_proxy": up,
        "proxy_id": pid,
        "block_webrtc": bool(d.get('webrtc')),
        **{k: old[k] for k in ('rot_time', 'rot_min', 'rot_dead') if k in old},
    }
    save_proxy_data(pd)

    ips = {ip} | ({old_ip} if IP_RE.match(old_ip or '') else set())
    res = apply_all(changed_macs={mac}, changed_ips=ips, include_extra=False)
    if up and pid in res.get('failed_pids', set()):
        detail = get_last_errors().get(pid, '')
        return bad("Proxy/VPN này không khởi động được — thiết bị đã được khóa an toàn (Fail-Closed) để không lộ IP gốc!" + (f" Lý do: {detail}" if detail else ""))
    return good(
        "Đã chuyển Proxy/VPN riêng cho thiết bị (các thiết bị khác không bị ảnh hưởng)"
        if up
        else "Đã đặt Mạng gốc riêng cho thiết bị"
    )


def act_rule_del(d):
    mac = str(d.get('mac', '')).upper()
    pd = load_proxy_data()
    old = pd['rules'].pop(mac, None)
    save_proxy_data(pd)
    old_ip = old.get('ip', '') if isinstance(old, dict) else ''
    ips = {old_ip} if IP_RE.match(old_ip or '') else set()
    apply_all(changed_macs={mac}, changed_ips=ips, include_extra=False)
    return good("Thiết bị đã theo chế độ mặc định")


def act_sub_add(d):
    url, auto = d.get('url', '').strip(), bool(d.get('auto'))
    if not url.startswith('http'):
        return bad("Link không hợp lệ")
    pd = load_proxy_data()
    if any(s['url'] == url for s in pd['subs']):
        return bad("Link đã tồn tại")
    try:
        items, via = parse_sub(url, with_via=True)
    except Exception:
        return bad("Không tải được link (đã thử trực tiếp và các Proxy/VPN hiện có)")
    if not items:
        return bad("Link rỗng hoặc không có server hợp lệ")
    pd['subs'].append({"url": url, "auto": auto, "last_up": int(time.time()), "via": via})
    merge_sub(pd, url, items)
    save_proxy_data(pd)
    return good(f"Đã thêm Sub và nhập {len(items)} server ({via})")


def act_sub_del(d):
    url = d.get('url')
    pd = load_proxy_data()
    pd['subs'] = [s for s in pd['subs'] if s['url'] != url]
    macs, subs, glob = drop_proxies(pd, {p['id'] for p in pd['proxies'] if p.get('sub_url') == url})
    save_proxy_data(pd)
    if macs or subs or glob:
        apply_all(changed_macs=macs, changed_subnets=subs, guard_global=glob, include_extra=False)
    return good("Đã xóa link Sub và các server kèm theo")


def act_sub_update(d):
    url = d.get('url')
    try:
        items, via = parse_sub(url, with_via=True)
    except Exception:
        return bad("Lỗi tải link (đã thử trực tiếp và các Proxy/VPN hiện có)")
    if not items:
        return bad("Link rỗng hoặc không có server hợp lệ")
    pd = load_proxy_data()
    for s in pd['subs']:
        if s['url'] == url:
            s['last_up'] = int(time.time())
            s['via'] = via
    merge_sub(pd, url, items)
    save_proxy_data(pd)
    # Chỉ cập nhật các proxy đang dùng nếu cấu hình thay đổi
    apply_all(include_extra=False)
    return good(f"Đã cập nhật lại {len(items)} server ({via})")
