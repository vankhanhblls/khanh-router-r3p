"""Quản lý quay PPPoE đơn luồng & đa luồng (Multi-PPPoE qua MACVLAN + Policy Routing)."""

import ipaddress
import re
import time

from core.shell import bad, good, later, log, run_batch, run_cmd, uci, uci_dump
from core.store import load_proxy_data, save_proxy_data
from network.system_info import wan_info

MAX_PPPOE_STREAMS = 16
PPPOE_TABLE_BASE = 210


def is_private_or_cgnat(ip):
    """Kiểm tra IP có phải dải riêng / CGNAT (100.64.0.0/10, 10.x, 172.16.x, 192.168.x) hay IP công khai thật."""
    if not ip:
        return False
    try:
        addr = ipaddress.IPv4Address(str(ip).strip())
        if addr.is_private or addr.is_loopback or addr.is_link_local:
            return True
        cgnat = ipaddress.IPv4Network('100.64.0.0/10')
        return addr in cgnat
    except Exception:
        return False


def _deterministic_mac(stream_id):
    """Sinh MAC nội bộ (locally administered unicast) ổn định cho từng luồng MACVLAN PPPoE."""
    sid = max(1, min(99, int(stream_id)))
    return f"02:4B:52:50:{(sid // 16):02X}:{(sid % 16) * 16 + (sid % 15) + 1:02X}"


def default_pppoe_cfg():
    return {
        "enabled": False,
        "mode": "single",       # 'single' (dùng WAN PPPoE chính) | 'multi' (quay đa luồng MACVLAN)
        "shared_auth": True,
        "shared_user": "",
        "shared_pass": "",
        "vlan_id": "",
        "count": 2,
        "streams": [
            {"id": 1, "name": "PPPoE-1", "user": "", "pass": "", "mac": _deterministic_mac(1), "enabled": True},
            {"id": 2, "name": "PPPoE-2", "user": "", "pass": "", "mac": _deterministic_mac(2), "enabled": True},
        ],
    }


def normalize_pppoe_cfg(raw):
    cfg = default_pppoe_cfg()
    if isinstance(raw, dict):
        cfg['enabled'] = bool(raw.get('enabled', False))
        cfg['mode'] = 'multi' if raw.get('mode') == 'multi' else 'single'
        cfg['shared_auth'] = bool(raw.get('shared_auth', True))
        cfg['shared_user'] = str(raw.get('shared_user', '') or '').strip()[:128]
        cfg['shared_pass'] = str(raw.get('shared_pass', '') or '').strip()[:128]
        vid = str(raw.get('vlan_id', '') or '').strip()
        cfg['vlan_id'] = vid if (vid.isdigit() and 1 <= int(vid) <= 4094) else ''
        try:
            cnt = max(1, min(MAX_PPPOE_STREAMS, int(raw.get('count') or 2)))
        except Exception:
            cnt = 2
        cfg['count'] = cnt
        raw_streams = raw.get('streams') if isinstance(raw.get('streams'), list) else []
        by_id = {}
        for s in raw_streams:
            if isinstance(s, dict) and str(s.get('id', '')).isdigit():
                by_id[int(s['id'])] = s
        streams = []
        for idx in range(1, cnt + 1):
            old = by_id.get(idx, {})
            mac = str(old.get('mac') or '').strip().upper()
            if not re.fullmatch(r'([0-9A-F]{2}:){5}[0-9A-F]{2}', mac):
                mac = _deterministic_mac(idx)
            nm = re.sub(r'[\x00-\x1f<>]', '', str(old.get('name') or f'PPPoE-{idx}')).strip()[:32] or f'PPPoE-{idx}'
            streams.append({
                "id": idx,
                "name": nm,
                "user": str(old.get('user') or '').strip()[:128],
                "pass": str(old.get('pass') or '').strip()[:128],
                "mac": mac,
                "enabled": bool(old.get('enabled', True)),
            })
        cfg['streams'] = streams
    return cfg


def load_pppoe_cfg():
    pd = load_proxy_data()
    return normalize_pppoe_cfg(pd.get('pppoe_multi'))


def detect_wan_phys():
    """Tự xác định cổng vật lý WAN (vd `wan` trên Xiaomi R3P DSA hoặc `eth0.2` trên swconfig)."""
    for opt in ('network.wan.device', 'network.wan.ifname'):
        val = (uci('get', opt) or '').strip().split()
        if val:
            dev = val[0]
            if not dev.startswith('pppoe_mv'):
                return dev
    return 'wan'


def _wan_fw_zone():
    out = uci('show', 'firewall')
    m = re.search(r"^firewall\.(\S+?)\.name='wan'", out, re.M)
    return m.group(1) if m else ''


def _cleanup_multi_uci():
    """Dọn toàn bộ cấu hình MACVLAN & interface PPPoE đa luồng cũ trước khi ghi lại."""
    nw = uci_dump('network')
    wan_z = _wan_fw_zone()
    changed_fw = False
    for sec in list(nw.keys()):
        if re.fullmatch(r'pppoe_(?:dev_|s)\d+', sec):
            uci('delete', f'network.{sec}')
            if wan_z and sec.startswith('pppoe_s'):
                uci('del_list', f'firewall.{wan_z}.network={sec}')
                changed_fw = True
    if changed_fw:
        uci('commit', 'firewall')


def sync_pppoe_uci(cfg):
    """Đồng bộ cấu hình PPPoE đơn luồng hoặc đa luồng xuống UCI (`network`, `firewall`)."""
    cfg = normalize_pppoe_cfg(cfg)
    _cleanup_multi_uci()

    if not cfg['enabled']:
        uci('commit', 'network')
        return True, "Đã tắt cấu hình PPPoE đa luồng"

    wan_phys = detect_wan_phys()
    base_dev = f"{wan_phys.split('.')[0]}.{cfg['vlan_id']}" if cfg['vlan_id'] else wan_phys

    if cfg['mode'] == 'single':
        user = cfg['shared_user'] or (cfg['streams'][0]['user'] if cfg['streams'] else '')
        pwd = cfg['shared_pass'] or (cfg['streams'][0]['pass'] if cfg['streams'] else '')
        uci('set', 'network.wan.proto=pppoe')
        uci('set', f'network.wan.username={user}')
        uci('set', f'network.wan.password={pwd}')
        if cfg['vlan_id']:
            uci('set', f'network.wan.device={base_dev}')
        uci('commit', 'network')
        later("/etc/init.d/network reload && ifup wan", 1)
        return True, "Đã lưu cấu hình quay PPPoE đơn luồng trên WAN chính"

    # Chế độ ĐA LUỒNG PPPoE: tạo MACVLAN độc lập + interface pppoe_s1..N
    wan_z = _wan_fw_zone()
    active_ifaces = []
    for s in cfg['streams']:
        if not s.get('enabled', True):
            continue
        sid = s['id']
        user = cfg['shared_user'] if cfg['shared_auth'] else (s['user'] or cfg['shared_user'])
        pwd = cfg['shared_pass'] if cfg['shared_auth'] else (s['pass'] or cfg['shared_pass'])
        if not user:
            continue
        dev_sec = f'pppoe_dev_{sid}'
        mv_name = f'pppoe_mv{sid}'
        if_sec = f'pppoe_s{sid}'

        for k, v in (
            (f'network.{dev_sec}', 'device'),
            (f'network.{dev_sec}.type', 'macvlan'),
            (f'network.{dev_sec}.name', mv_name),
            (f'network.{dev_sec}.ifname', base_dev),
            (f'network.{dev_sec}.mode', 'private'),
            (f'network.{dev_sec}.macaddr', s['mac']),
            (f'network.{if_sec}', 'interface'),
            (f'network.{if_sec}.proto', 'pppoe'),
            (f'network.{if_sec}.device', mv_name),
            (f'network.{if_sec}.username', user),
            (f'network.{if_sec}.password', pwd),
            (f'network.{if_sec}.ipv6', '0'),
            (f'network.{if_sec}.peerdns', '0'),
            (f'network.{if_sec}.defaultroute', '1' if not active_ifaces else '0'),
            (f'network.{if_sec}.metric', str(15 + sid)),
        ):
            uci('set', f'{k}={v}')
        if wan_z:
            uci('add_list', f'firewall.{wan_z}.network={if_sec}')
        active_ifaces.append(if_sec)

    uci('commit', 'network')
    if wan_z:
        uci('commit', 'firewall')

    if active_ifaces:
        up_cmd = ' ; '.join(f'ifup {ifc}' for ifc in active_ifaces)
        later(f"/etc/init.d/network reload; sleep 2; {up_cmd}", 1)
    else:
        later("/etc/init.d/network reload", 1)
    return True, f"Đã cấu hình {len(active_ifaces)} luồng quay PPPoE song song"


def _gw_of_iface(wi):
    for r in wi.get('route', []):
        if r.get('target') == '0.0.0.0':
            return r.get('nexthop', '')
    return ''


def get_pppoe_streams_status(cfg=None):
    """Đọc trạng thái thực tế từng luồng PPPoE (đơn luồng WAN hoặc đa luồng pppoe_s1..N)."""
    cfg = normalize_pppoe_cfg(cfg if cfg is not None else load_pppoe_cfg())
    out = []

    if cfg['mode'] == 'multi' and cfg['enabled']:
        for s in cfg['streams']:
            sid = s['id']
            ifc = f'pppoe_s{sid}'
            wi = wan_info(ifc)
            addrs = wi.get('ipv4-address') or []
            ip = addrs[0].get('address', '') if addrs else ''
            l3 = wi.get('l3_device') or wi.get('device') or f'pppoe-{ifc}'
            gw = _gw_of_iface(wi)
            up = bool(wi.get('up') and ip)
            user = cfg['shared_user'] if cfg['shared_auth'] else (s['user'] or cfg['shared_user'])
            out.append({
                "id": sid,
                "iface": ifc,
                "name": s['name'],
                "enabled": bool(s.get('enabled', True)),
                "user": user,
                "mac": s['mac'],
                "up": up,
                "ip": ip,
                "gw": gw,
                "l3_device": l3,
                "uptime": int(wi.get('uptime') or 0),
                "is_cgnat": is_private_or_cgnat(ip),
                "table": PPPOE_TABLE_BASE + sid,
            })
        return out

    # Đơn luồng: đọc WAN chính (ưu tiên khi đang ở chế độ PPPoE hoặc WAN hiện hành)
    wi = wan_info('wan')
    proto = uci('get', 'network.wan.proto') or wi.get('proto', '')
    addrs = wi.get('ipv4-address') or []
    ip = addrs[0].get('address', '') if addrs else ''
    l3 = wi.get('l3_device') or wi.get('device') or ''
    gw = _gw_of_iface(wi)
    up = bool(wi.get('up') and ip)
    out.append({
        "id": 1,
        "iface": 'wan',
        "name": 'WAN-PPPoE' if proto == 'pppoe' else 'WAN-Chính',
        "enabled": True,
        "user": uci('get', 'network.wan.username') or cfg['shared_user'],
        "mac": '',
        "up": up,
        "ip": ip,
        "gw": gw,
        "l3_device": l3,
        "uptime": int(wi.get('uptime') or 0),
        "is_cgnat": is_private_or_cgnat(ip),
        "proto": proto,
        "table": PPPOE_TABLE_BASE + 1,
    })
    return out


def sync_pppoe_policy_routes(streams=None):
    """Thiết lập bảng định tuyến riêng (`table 211..226`) & `ip rule from <ip>` cho từng luồng PPPoE
    để Proxy/VPN Server gắn `sendThrough: <ip>` đi ra ĐÚNG luồng PPPoE & nhận gói phản hồi chuẩn xác!
    """
    if streams is None:
        streams = get_pppoe_streams_status()
    cmds = []
    # Dọn trước các rule ưu tiên trong dải 211..226
    for i in range(1, MAX_PPPOE_STREAMS + 1):
        tb = PPPOE_TABLE_BASE + i
        cmds.append(f"ip rule del pref {tb} 2>/dev/null || true")
        cmds.append(f"ip route flush table {tb} 2>/dev/null || true")

    for s in streams:
        if not s.get('up') or not s.get('ip') or not s.get('l3_device'):
            continue
        tb = int(s.get('table') or (PPPOE_TABLE_BASE + int(s['id'])))
        ip = s['ip']
        dev = s['l3_device']
        gw = s.get('gw') or ''
        if gw and gw != ip:
            cmds.append(f"ip route replace default via {gw} dev {dev} table {tb} 2>/dev/null || ip route replace default dev {dev} table {tb} 2>/dev/null || true")
        else:
            cmds.append(f"ip route replace default dev {dev} table {tb} 2>/dev/null || true")
        cmds.append(f"ip rule add from {ip}/32 table {tb} pref {tb} 2>/dev/null || true")

    if cmds:
        run_batch(cmds)
    return True


def redial_pppoe_stream(target='all'):
    """Quay lại PPPoE để nhận IP công khai mới cho 1 luồng hoặc tất cả luồng."""
    cfg = load_pppoe_cfg()
    if cfg['mode'] == 'multi' and cfg['enabled']:
        if str(target) == 'all':
            ifaces = [f"pppoe_s{s['id']}" for s in cfg['streams'] if s.get('enabled', True)]
        elif str(target).isdigit():
            sid = int(target)
            ifaces = [f"pppoe_s{sid}"] if 1 <= sid <= MAX_PPPOE_STREAMS else []
        else:
            ifaces = []
        if not ifaces:
            return bad("Không tìm thấy luồng PPPoE cần quay lại")
        cmd = ' ; '.join(f"(ifdown {i}; sleep 1; ifup {i})" for i in ifaces)
        later(cmd, 1)
        return good(f"Đang quay lại {len(ifaces)} luồng PPPoE để nhận IP mới (chờ 5–12 giây)…")

    # Đơn luồng: quay lại WAN chính
    later("ifdown wan; sleep 1; ifup wan", 1)
    return good("Đang quay lại PPPoE WAN chính để nhận IP mới (chờ 5–10 giây)…")


def act_pppoe_save(d):
    """Lưu cấu hình PPPoE đơn luồng / đa luồng & áp dụng ngay."""
    pd = load_proxy_data()
    cur = normalize_pppoe_cfg(pd.get('pppoe_multi'))
    raw = {
        "enabled": bool(d.get('enabled', True)),
        "mode": 'multi' if d.get('mode') == 'multi' else 'single',
        "shared_auth": bool(d.get('shared_auth', True)),
        "shared_user": d.get('shared_user', cur['shared_user']),
        "shared_pass": d.get('shared_pass', cur['shared_pass']),
        "vlan_id": d.get('vlan_id', ''),
        "count": d.get('count', cur['count']),
        "streams": d.get('streams') if isinstance(d.get('streams'), list) else cur['streams'],
    }
    cfg = normalize_pppoe_cfg(raw)
    if cfg['enabled']:
        if cfg['shared_auth'] and not cfg['shared_user']:
            return bad("Vui lòng nhập tài khoản PPPoE")
        if not cfg['shared_auth']:
            has_any = any((s.get('enabled', True) and (s.get('user') or cfg['shared_user'])) for s in cfg['streams'])
            if not has_any:
                return bad("Vui lòng nhập ít nhất 1 tài khoản PPPoE cho các luồng đang bật")
    pd['pppoe_multi'] = cfg
    save_proxy_data(pd)
    ok, msg = sync_pppoe_uci(cfg)
    if not ok:
        return bad(msg)
    # Sau khi PPPoE lên, đồng bộ lại Proxy Server nếu đang bật
    try:
        from proxy.server_mgr import apply_proxy_server
        import threading
        def _delayed_srv():
            time.sleep(10)
            apply_proxy_server(force=True)
        threading.Thread(target=_delayed_srv, daemon=True).start()
    except Exception:
        pass
    return good(msg)


def act_pppoe_redial(d):
    target = d.get('id', 'all')
    res = redial_pppoe_stream(target)
    if res.get('ok'):
        try:
            from proxy.server_mgr import apply_proxy_server
            import threading
            def _refresh_after_redial():
                time.sleep(10)
                apply_proxy_server(force=True)
            threading.Thread(target=_refresh_after_redial, daemon=True).start()
        except Exception:
            pass
    return res
