"""Trình tạo & quản lý Proxy / VPN Server tích hợp sẵn trên Khanh Router OS.

- Hỗ trợ đa giao thức: SOCKS5, HTTP Proxy, VLESS, VMess.
- Hỗ trợ gắn riêng từng luồng PPPoE (đơn luồng hoặc đa luồng Multi-PPPoE) qua `sendThrough` + policy routing.
- Tự động sinh đồng thời Link Cục bộ (LAN) và Link Công khai (Public IP / DDNS) kèm nút sao chép & đồng bộ kho Proxy.
- Chạy bằng tiến trình Xray riêng biệt (`/tmp/xray_srv.json`), hoàn toàn độc lập với định tuyến Proxy của thiết bị LAN.
"""

import base64
import json
import os
import re
import secrets
import signal
import subprocess
import threading
import urllib.parse
import uuid

from core.config import HOST_RE
from core.shell import bad, good, log, run_batch, run_cmd
from core.store import load_proxy_data, save_proxy_data
from network.pppoe_multi import (
    get_pppoe_streams_status,
    load_pppoe_cfg,
    sync_pppoe_policy_routes,
)
from network.system_info import lan_net
from proxy.xray_mgr import _optimal_gogc, _test_xray_config, xray_bin, xray_cmd

SRV_CONF = '/tmp/xray_srv.json'
SRV_TMP_CONF = '/tmp/xray_srv_tmp.json'
SRV_LOG = '/tmp/xray_srv.log'
SRV_LOCK = threading.Lock()
SRV_PROCS = {"proc": None, "sig": "", "last_err": ""}

PROTO_OFFSETS = {
    'socks5': 0,
    'http': 1,
    'vless': 2,
    'vmess': 3,
}
VALID_PROTOS = ('socks5', 'http', 'vless', 'vmess')


def _gen_pass():
    alphabet = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    return ''.join(secrets.choice(alphabet) for _ in range(12))


def default_server_cfg():
    return {
        "enabled": False,
        "protocols": ["socks5", "http", "vless"],
        "base_port": 10800,
        "user": "khanh",
        "pass": _gen_pass(),
        "uuid": str(uuid.uuid4()),
        "public_access": True,
        "public_host": "",
        "auto_sync_wan": True,
    }


def normalize_server_cfg(raw):
    cfg = default_server_cfg()
    if isinstance(raw, dict) and raw:
        cfg['enabled'] = bool(raw.get('enabled', False))
        protos = raw.get('protocols')
        if isinstance(protos, list):
            clean = [p for p in protos if p in VALID_PROTOS]
            cfg['protocols'] = clean or ['socks5']
        try:
            bp = int(raw.get('base_port') or 10800)
            cfg['base_port'] = max(1025, min(60000, bp))
        except Exception:
            cfg['base_port'] = 10800
        user = re.sub(r'[^A-Za-z0-9._-]', '', str(raw.get('user') or 'khanh').strip())[:48]
        cfg['user'] = user or 'khanh'
        pw = re.sub(r'[\s\x00-\x1f"\']', '', str(raw.get('pass') or '').strip())[:64]
        cfg['pass'] = pw or cfg['pass']
        uid = str(raw.get('uuid') or '').strip()
        if re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', uid):
            cfg['uuid'] = uid.lower()
        cfg['public_access'] = bool(raw.get('public_access', True))
        ph = str(raw.get('public_host') or '').strip()
        cfg['public_host'] = ph if (ph and HOST_RE.match(ph)) else ''
        cfg['auto_sync_wan'] = bool(raw.get('auto_sync_wan', True))
    return cfg


def load_server_cfg():
    pd = load_proxy_data()
    raw = pd.get('proxy_server')
    cfg = normalize_server_cfg(raw)
    if not raw or not raw.get('pass') or not raw.get('uuid'):
        pd['proxy_server'] = cfg
        try:
            save_proxy_data(pd)
        except Exception:
            pass
    return cfg


def _make_uri(proto, host, port, user, pw, uid, label):
    if not host:
        return ''
    enc_lbl = urllib.parse.quote(label, safe='')
    if proto == 'socks5':
        auth = f"{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(pw, safe='')}@" if user else ''
        return f"socks5://{auth}{host}:{port}#{enc_lbl}"
    if proto == 'http':
        auth = f"{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(pw, safe='')}@" if user else ''
        return f"http://{auth}{host}:{port}#{enc_lbl}"
    if proto == 'vless':
        return f"vless://{uid}@{host}:{port}?encryption=none&security=none&type=tcp#{enc_lbl}"
    if proto == 'vmess':
        obj = {
            "v": "2", "ps": label, "add": host, "port": str(port),
            "id": uid, "aid": "0", "scy": "auto", "net": "tcp",
            "type": "none", "host": "", "path": "", "tls": "",
        }
        b64 = base64.b64encode(json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode('utf-8')).decode('ascii')
        return f"vmess://{b64}"
    return ''


def _make_short(proto, host, port, user, pw):
    if not host or proto not in ('socks5', 'http'):
        return ''
    return f"{host}:{port}:{user}:{pw}" if user else f"{host}:{port}"


def build_server_entries(srv_cfg, streams, lan_ip='192.168.5.1'):
    """Tạo danh sách điểm cuối Proxy/VPN Server đầy đủ Link Cục bộ (LAN) & Link Công khai (Public WAN)."""
    srv_cfg = normalize_server_cfg(srv_cfg)
    active_streams = [s for s in (streams or []) if s.get('enabled', True)]
    if not active_streams:
        active_streams = [{
            "id": 1, "iface": "wan", "name": "WAN-Chính", "enabled": True,
            "up": False, "ip": "", "is_cgnat": False,
        }]

    entries = []
    base_port = srv_cfg['base_port']
    user, pw, uid = srv_cfg['user'], srv_cfg['pass'], srv_cfg['uuid']
    custom_pub = srv_cfg.get('public_host', '')

    for idx, st in enumerate(active_streams):
        sid = int(st.get('id') or (idx + 1))
        sname = st.get('name') or f"PPPoE-{sid}"
        pub_host = custom_pub or st.get('ip') or ''
        for proto in srv_cfg['protocols']:
            port = base_port + idx * 10 + PROTO_OFFSETS[proto]
            if port > 65530:
                continue
            loc_label = f"{sname}-{proto.upper()}-LAN"
            pub_label = f"{sname}-{proto.upper()}-Public"
            entries.append({
                "stream_id": sid,
                "stream_name": sname,
                "iface": st.get('iface', 'wan'),
                "stream_up": bool(st.get('up')),
                "stream_ip": st.get('ip', ''),
                "is_cgnat": bool(st.get('is_cgnat')),
                "proto": proto,
                "port": port,
                "user": user if proto in ('socks5', 'http') else '',
                "pass": pw if proto in ('socks5', 'http') else '',
                "uuid": uid if proto in ('vless', 'vmess') else '',
                "local_host": lan_ip,
                "public_host": pub_host,
                "local_link": _make_uri(proto, lan_ip, port, user, pw, uid, loc_label),
                "public_link": _make_uri(proto, pub_host, port, user, pw, uid, pub_label) if pub_host else '',
                "local_short": _make_short(proto, lan_ip, port, user, pw),
                "public_short": _make_short(proto, pub_host, port, user, pw) if pub_host else '',
            })
    return entries


def build_server_xray_config(entries, multi_mode=False):
    """Sinh file cấu hình Xray Server (`/tmp/xray_srv.json`) ánh xạ từng cổng vào đúng luồng PPPoE."""
    inbounds = []
    outbounds = []
    rules = []
    seen_out = set()

    for e in entries:
        sid = e['stream_id']
        proto = e['proto']
        in_tag = f"in_s{sid}_{proto}"
        out_tag = f"out_s{sid}"

        if proto == 'socks5':
            ib = {
                "tag": in_tag, "listen": "0.0.0.0", "port": e['port'], "protocol": "socks",
                "settings": {
                    "auth": "password" if e['user'] else "noauth",
                    "udp": True,
                },
            }
            if e['user']:
                ib['settings']['accounts'] = [{"user": e['user'], "pass": e['pass']}]
        elif proto == 'http':
            ib = {
                "tag": in_tag, "listen": "0.0.0.0", "port": e['port'], "protocol": "http",
                "settings": {},
            }
            if e['user']:
                ib['settings']['accounts'] = [{"user": e['user'], "pass": e['pass']}]
        elif proto == 'vless':
            ib = {
                "tag": in_tag, "listen": "0.0.0.0", "port": e['port'], "protocol": "vless",
                "settings": {
                    "clients": [{"id": e['uuid']}],
                    "decryption": "none",
                },
                "streamSettings": {"network": "tcp"},
            }
        elif proto == 'vmess':
            ib = {
                "tag": in_tag, "listen": "0.0.0.0", "port": e['port'], "protocol": "vmess",
                "settings": {
                    "clients": [{"id": e['uuid'], "alterId": 0}],
                },
                "streamSettings": {"network": "tcp"},
            }
        else:
            continue

        inbounds.append(ib)

        if out_tag not in seen_out:
            seen_out.add(out_tag)
            ob = {
                "tag": out_tag,
                "protocol": "freedom",
                "settings": {"domainStrategy": "UseIPv4"},
                "streamSettings": {"sockopt": {"tcpNoDelay": True, "tcpKeepAliveInterval": 30}},
            }
            # Gắn sendThrough = IP của đúng luồng PPPoE để đi ra đúng đường truyền PPPoE đó!
            if multi_mode and e.get('stream_ip'):
                ob['sendThrough'] = e['stream_ip']
            outbounds.append(ob)

        rules.append({
            "type": "field",
            "inboundTag": [in_tag],
            "outboundTag": out_tag,
        })

    if not outbounds:
        outbounds.append({"tag": "direct", "protocol": "freedom"})

    return {
        "log": {"loglevel": "warning", "error": SRV_LOG},
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }


def _find_server_pids():
    pids = []
    try:
        for name in os.listdir('/proc'):
            if not name.isdigit():
                continue
            try:
                raw = open(f'/proc/{name}/cmdline', 'rb').read().decode('utf-8', 'ignore')
                if SRV_CONF in raw:
                    pids.append(int(name))
            except Exception:
                continue
    except Exception:
        pass
    return pids


def server_running():
    p = SRV_PROCS.get('proc')
    if p is not None and p.poll() is None:
        return True
    return bool(_find_server_pids())


def stop_proxy_server():
    p = SRV_PROCS.get('proc')
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=3)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    SRV_PROCS['proc'] = None
    SRV_PROCS['sig'] = ''
    for pid in _find_server_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass


def sync_server_firewall(srv_cfg, entries):
    """Mở/đóng cổng trên chain riêng `KH_PSRV` trong `INPUT` cho phép kết nối Public WAN tới Proxy/VPN Server."""
    cmds = [
        "iptables -w -N KH_PSRV 2>/dev/null || true",
        "iptables -w -F KH_PSRV",
        "iptables -w -C INPUT -j KH_PSRV 2>/dev/null || iptables -w -I INPUT 1 -j KH_PSRV",
    ]
    if srv_cfg.get('enabled') and srv_cfg.get('public_access'):
        seen_ports = set()
        for e in entries:
            pt = int(e['port'])
            if pt in seen_ports:
                continue
            seen_ports.add(pt)
            cmds.append(f"iptables -w -A KH_PSRV -p tcp --dport {pt} -j ACCEPT")
            if e['proto'] == 'socks5':
                cmds.append(f"iptables -w -A KH_PSRV -p udp --dport {pt} -j ACCEPT")
    run_batch(cmds)


def apply_proxy_server(force=False):
    """Khởi động / đồng bộ Proxy & VPN Server và bảng định tuyến Multi-PPPoE."""
    with SRV_LOCK:
        pppoe_cfg = load_pppoe_cfg()
        srv_cfg = load_server_cfg()
        streams = get_pppoe_streams_status(pppoe_cfg)

        # Luôn đồng bộ policy routing cho các luồng PPPoE đa luồng đang UP
        if pppoe_cfg.get('enabled') and pppoe_cfg.get('mode') == 'multi':
            sync_pppoe_policy_routes(streams)

        lan_ip = lan_net()[1]
        entries = build_server_entries(srv_cfg, streams, lan_ip=lan_ip)

        if not srv_cfg.get('enabled'):
            stop_proxy_server()
            sync_server_firewall(srv_cfg, [])
            SRV_PROCS['last_err'] = ''
            return True, "Proxy/VPN Server đang tắt"

        multi_mode = bool(pppoe_cfg.get('enabled') and pppoe_cfg.get('mode') == 'multi')
        conf = build_server_xray_config(entries, multi_mode=multi_mode)
        sig = json.dumps(conf, sort_keys=True) + f"|pub={srv_cfg['public_access']}"
        if not force and server_running() and SRV_PROCS['sig'] == sig:
            return True, "Proxy/VPN Server đang hoạt động ổn định"

        xb = xray_bin()
        if not xb:
            SRV_PROCS['last_err'] = "Thiếu nhân định tuyến Proxy/VPN trên thiết bị"
            sync_server_firewall(srv_cfg, [])
            return False, SRV_PROCS['last_err']

        with open(SRV_TMP_CONF, 'w', encoding='utf-8') as f:
            json.dump(conf, f)
        ok_chk, out_chk = _test_xray_config(SRV_TMP_CONF)
        if not ok_chk:
            SRV_PROCS['last_err'] = f"Cấu hình server không hợp lệ: {(out_chk or '')[:220]}"
            log("[ProxyServer]", SRV_PROCS['last_err'])
            return False, SRV_PROCS['last_err']

        stop_proxy_server()
        os.replace(SRV_TMP_CONF, SRV_CONF)
        env = dict(os.environ, GOGC=_optimal_gogc())
        try:
            with open(SRV_LOG, 'a', encoding='utf-8') as lf:
                proc = subprocess.Popen(xray_cmd(SRV_CONF, test=False), stdout=lf, stderr=lf, env=env)
            SRV_PROCS['proc'] = proc
            SRV_PROCS['sig'] = sig
            SRV_PROCS['last_err'] = ''
        except Exception as e:
            SRV_PROCS['last_err'] = f"Không khởi chạy được Proxy Server: {e}"
            log("[ProxyServer]", SRV_PROCS['last_err'])
            return False, SRV_PROCS['last_err']

        sync_server_firewall(srv_cfg, entries)
        return True, f"Đã khởi chạy Proxy/VPN Server ({len(entries)} cổng đang mở)"


# ---- Actions ----

def act_psrv_status(d):
    pppoe_cfg = load_pppoe_cfg()
    srv_cfg = load_server_cfg()
    streams = get_pppoe_streams_status(pppoe_cfg)
    lan_ip = lan_net()[1]
    entries = build_server_entries(srv_cfg, streams, lan_ip=lan_ip)
    return {
        "ok": True,
        "running": server_running(),
        "last_err": SRV_PROCS.get('last_err', ''),
        "lan_ip": lan_ip,
        "pppoe": pppoe_cfg,
        "server": srv_cfg,
        "streams": streams,
        "entries": entries,
    }


def act_psrv_save(d):
    pd = load_proxy_data()
    cur = load_server_cfg()
    protos = d.get('protocols')
    if isinstance(protos, str):
        protos = [x.strip() for x in protos.split(',') if x.strip()]
    raw = {
        "enabled": bool(d.get('enabled', cur['enabled'])),
        "protocols": protos if isinstance(protos, list) else cur['protocols'],
        "base_port": d.get('base_port', cur['base_port']),
        "user": d.get('user', cur['user']),
        "pass": d.get('pass', cur['pass']),
        "uuid": d.get('uuid', cur['uuid']),
        "public_access": bool(d.get('public_access', cur['public_access'])),
        "public_host": d.get('public_host', cur['public_host']),
        "auto_sync_wan": bool(d.get('auto_sync_wan', cur['auto_sync_wan'])),
    }
    cfg = normalize_server_cfg(raw)
    if not cfg['protocols']:
        return bad("Hãy chọn ít nhất 1 giao thức (SOCKS5, HTTP, VLESS hoặc VMess)")
    if len(cfg['pass']) < 4:
        return bad("Mật khẩu Proxy Server cần tối thiểu 4 ký tự")
    pd['proxy_server'] = cfg
    save_proxy_data(pd)
    ok, msg = apply_proxy_server(force=True)
    return good(msg) if ok else bad(msg)


def act_psrv_toggle(d):
    pd = load_proxy_data()
    cfg = load_server_cfg()
    cfg['enabled'] = bool(d.get('enabled'))
    pd['proxy_server'] = cfg
    save_proxy_data(pd)
    ok, msg = apply_proxy_server(force=True)
    return good(msg) if ok else bad(msg)


def act_psrv_import_local(d):
    """Đưa các Proxy cục bộ (LAN) vừa tạo vào Kho Proxy để gán cho từng thiết bị hoặc Wi-Fi ảo."""
    pppoe_cfg = load_pppoe_cfg()
    srv_cfg = load_server_cfg()
    streams = get_pppoe_streams_status(pppoe_cfg)
    lan_ip = lan_net()[1]
    entries = build_server_entries(srv_cfg, streams, lan_ip=lan_ip)
    want_proto = str(d.get('proto') or 'socks5').lower()
    if want_proto not in VALID_PROTOS:
        want_proto = 'socks5'
    picked = [e for e in entries if e['proto'] == want_proto] or entries
    if not picked:
        return bad("Chưa có cổng Proxy Server nào để đồng bộ")

    pd = load_proxy_data()
    existing = {(p.get('type'), str(p.get('ip')), str(p.get('port'))) for p in pd['proxies']}
    added = 0
    for e in picked:
        key = (e['proto'], lan_ip, str(e['port']))
        if key in existing:
            continue
        pid = f"srv_{e['stream_id']}_{e['proto']}_{int(secrets.randbelow(9000) + 1000)}"
        item = {
            "id": pid,
            "name": f"{e['stream_name']} ({e['proto'].upper()})",
            "type": e['proto'],
            "ip": lan_ip,
            "port": str(e['port']),
            "user": e['user'],
            "pass": e['pass'],
            "uuid": e['uuid'],
            "network": "tcp",
            "security": "none",
            "status": "Live" if e['stream_up'] else "Unchecked",
            "ping": "1ms" if e['stream_up'] else "",
            "ip_out": e['stream_ip'],
        }
        pd['proxies'].append(item)
        existing.add(key)
        added += 1
    save_proxy_data(pd)
    return good(f"Đã thêm {added} proxy nội bộ vào Kho Proxy & VPN" if added else "Tất cả proxy của server đã có sẵn trong Kho Proxy")
