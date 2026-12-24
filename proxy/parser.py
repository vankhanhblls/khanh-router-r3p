import base64
import json
import os
import random
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from core.config import HOST_RE, PTYPES
from core.shell import pick_free_port
from core.store import load_proxy_data, save_proxy_data, valid_proxy

SMART_ROUTE = {"id": "", "name": "Trực tiếp", "t": 0}


def b64decode_pad(s):
    try:
        s = s.strip().replace('-', '+').replace('_', '/')
        s += '=' * (-len(s) % 4)
        return base64.b64decode(s).decode('utf-8', errors='ignore')
    except Exception:
        return ""


def _flag(v):
    return str(v).lower() in ('1', 'true', 'yes', 'on')


def build_outbound(p, tag, mux=False):
    t, ip, port = p['type'].lower(), p['ip'], int(p['port'])

    if t in ('vmess', 'vless'):
        u = p.get('uuid', p.get('user', ''))
        if t == 'vless':
            user = {"id": u, "encryption": "none"}
            if p.get('flow'):
                user['flow'] = p['flow']
        else:
            user = {"id": u, "alterId": int(p.get('alterId') or 0), "security": p.get('scy') or 'auto'}
        o = {
            "protocol": t,
            "tag": tag,
            "settings": {"vnext": [{"address": ip, "port": port, "users": [user]}]},
        }

        net = (p.get('network') or 'tcp').lower()
        sec = (p.get('security') or 'none').lower()
        path, host = p.get('path') or '', (p.get('host') or '').strip()
        ss = {"network": 'h2' if net == 'http' else net}
        if net == 'ws':
            ss['wsSettings'] = {"path": path or '/'}
            if host:
                ss['wsSettings']['headers'] = {"Host": host}
        elif net == 'grpc':
            ss['grpcSettings'] = {"serviceName": path}
        elif net in ('h2', 'http'):
            ss['httpSettings'] = {"path": path or '/'}
            if host:
                ss['httpSettings']['host'] = [host]
        elif net == 'httpupgrade':
            ss['httpupgradeSettings'] = {"path": path or '/', "host": host}
        elif net in ('xhttp', 'splithttp'):
            ss['network'] = 'xhttp'
            ss['xhttpSettings'] = {"path": path or '/', "host": host}

        sni = (p.get('sni') or '').strip() or host
        if sec == 'tls':
            tls = {"allowInsecure": _flag(p['insecure']) if 'insecure' in p else True}
            if sni:
                tls['serverName'] = sni
            if p.get('fp'):
                tls['fingerprint'] = p['fp']
            if p.get('alpn'):
                tls['alpn'] = [x for x in p['alpn'].split(',') if x]
            ss['security'], ss['tlsSettings'] = 'tls', tls
        elif sec == 'reality':
            ss['security'] = 'reality'
            ss['realitySettings'] = {
                "serverName": sni,
                "fingerprint": p.get('fp') or 'chrome',
                "publicKey": p.get('pbk', ''),
                "shortId": p.get('sid', ''),
                "spiderX": p.get('spx', ''),
            }
        ss.setdefault('sockopt', {}).update({"tcpNoDelay": True, "tcpFastOpen": True, "tcpKeepAliveInterval": 30})
        o['streamSettings'] = ss
        if mux and not p.get('flow') and net not in ('grpc', 'h2', 'http', 'xhttp'):
            o['mux'] = {"enabled": True, "concurrency": 8}
        return o

    u, pw = p.get('user', ''), p.get('pass', '')
    srv = {"address": ip, "port": port}
    if u and pw:
        srv["users"] = [{"user": u, "pass": pw}]
    o = {
        "protocol": 'socks' if 'socks' in t else 'http',
        "tag": tag,
        "settings": {"servers": [srv]},
        "streamSettings": {"sockopt": {"tcpNoDelay": True, "tcpFastOpen": True, "tcpKeepAliveInterval": 30}},
    }
    if t == 'https':
        o['streamSettings']['security'] = 'tls'
    return o


def tcp_ping(ip, port, to=3):
    t = time.time()
    try:
        with socket.create_connection((ip, int(port)), timeout=to):
            pass
        return int((time.time() - t) * 1000)
    except Exception:
        return -1


def tcp_all(ids=None, allow_relay=True):
    """TCP ping tất cả (hoặc danh sách `ids`) server Proxy/VPN.
    Nếu không có WAN hoặc có server lỗi khi ping trực tiếp -> tự động tìm 1 Proxy/VPN đang sống
    và TCP ping những server lỗi xuyên qua relay đó!
    """
    d = load_proxy_data()
    items = [p for p in d['proxies'] if ids is None or p['id'] in ids]
    with ThreadPoolExecutor(24) as ex:
        res = list(ex.map(lambda p: tcp_ping(p['ip'], p['port']), items))

    direct_alive_ids = [p['id'] for p, ms in zip(items, res) if ms >= 0]
    failed_items = [p for p, ms in zip(items, res) if ms < 0]

    relay_map, relay_name = {}, ''
    if allow_relay and failed_items and len(d.get('proxies', [])) > 1:
        try:
            from proxy.smart_egress import tcp_ping_batch_via_relay
            relay_map, relay_name = tcp_ping_batch_via_relay(failed_items, direct_alive_ids=direct_alive_ids)
        except Exception:
            relay_map, relay_name = {}, ''

    d = load_proxy_data()
    m = {p['id']: p for p in d['proxies']}
    for p, ms in zip(items, res):
        pid = p['id']
        if pid not in m:
            continue
        if ms >= 0:
            m[pid]['tcp'] = ms
            m[pid]['tcp_via'] = ''
        elif pid in relay_map and relay_map[pid] >= 0:
            m[pid]['tcp'] = relay_map[pid]
            m[pid]['tcp_via'] = relay_name
        else:
            m[pid]['tcp'] = -1
            m[pid]['tcp_via'] = ''
    save_proxy_data(d)
    return d


def proxy_session(p):
    """Tạo tunnel cục bộ tạm cho 1 proxy (không đụng dải cổng 10000-29999 của proxy định tuyến)."""
    from proxy.xray_mgr import xray_bin, xray_cmd

    t, u, pw, q = p['type'].lower(), p.get('user', ''), p.get('pass', ''), urllib.parse.quote
    if t in ('vmess', 'vless'):
        if not xray_bin():
            raise RuntimeError('Chưa cài xray-core')
        port = pick_free_port(32000, 45000, '127.0.0.1')
        path = f'/tmp/.khanh_tun_{os.getpid()}_{port}.json'
        conf = {
            "log": {"loglevel": "none"},
            "inbounds": [{"port": port, "listen": "127.0.0.1", "protocol": "http"}],
            "outbounds": [build_outbound(p, 'tun')],
        }
        with open(path, 'w') as f:
            json.dump(conf, f)
        env = {**os.environ, "GOGC": "20"}
        proc = subprocess.Popen(
            xray_cmd(path, test=False),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        ready = False
        for _ in range(65):
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                    ready = True
                    break
            except Exception:
                time.sleep(0.15)

        def done():
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=1)
            except Exception:
                pass
            try:
                os.remove(path)
            except Exception:
                pass

        if not ready:
            done()
            raise RuntimeError(f"Xray không mở được cổng tunnel cho {p.get('name', p.get('id', ''))}")

        return ['-x', f'http://127.0.0.1:{port}'], done
    if t.startswith('socks'):
        auth = f"{q(u)}:{q(pw)}@" if u and pw else ""
        return ['-x', f"{'socks5h' if t == 'socks5' else 'socks4'}://{auth}{p['ip']}:{p['port']}"], (lambda: None)
    return (
        ['-x', f"{'https' if t == 'https' else 'http'}://{p['ip']}:{p['port']}"]
        + (['-U', f'{u}:{pw}'] if u and pw else []),
        (lambda: None),
    )


def smart_proxy_candidates(limit=15, prefer=''):
    try:
        from proxy.smart_egress import discover_alive_proxies
        return discover_alive_proxies(limit=limit, prefer=prefer, include_dead=True)
    except Exception:
        return []


def fetch_url_smart(url, headers=None, timeout_direct=8, timeout_proxy=25, min_size=1, max_size=20000000, prefer=''):
    from proxy.smart_egress import EGRESS_STATE, smart_fetch

    data, via = smart_fetch(
        url,
        method='GET',
        headers=headers,
        timeout_direct=timeout_direct,
        timeout_proxy=timeout_proxy,
        min_size=min_size,
        max_size=max_size,
        prefer=prefer,
    )
    SMART_ROUTE.update(
        id='' if via == 'Trực tiếp' else EGRESS_STATE.get('proxy_id', ''),
        name=via,
        t=time.time(),
    )
    return data, via


def parse_bulk(raw):
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        t, user, pw, ip, port = 'http', '', '', '', ''
        if '://' in line:
            t, line = line.split('://', 1)
        parts = line.split(':')
        if '@' in line:
            up, ipp = line.split('@', 1)
            user, pw = (up.split(':', 1) + [''])[:2]
            ip, port = (ipp.split(':', 1) + [''])[:2]
        elif len(parts) == 4:
            ip, port, user, pw = parts
        elif len(parts) >= 2:
            ip, port = parts[0], parts[1]

        if t.lower() in PTYPES and HOST_RE.match(ip) and port.isdigit():
            out.append(dict(name=f"{t.upper()} {ip[-8:]}", type=t.lower(), ip=ip, port=port, user=user, **{'pass': pw}))
    return out


def parse_link(line):
    line = line.strip()
    if line.startswith('vmess://'):
        v = json.loads(b64decode_pad(line[8:]))
        host = str(v.get('host') or '')
        return {
            "name": str(v.get('ps') or f"VMESS_{v.get('add', '')}"),
            "type": "vmess",
            "ip": str(v.get('add', '')),
            "port": str(v.get('port', '')),
            "uuid": str(v.get('id', '')),
            "alterId": str(v.get('aid') or 0),
            "scy": str(v.get('scy') or 'auto'),
            "network": str(v.get('net') or 'tcp'),
            "security": "tls" if str(v.get('tls')) == 'tls' else "none",
            "path": str(v.get('path') or ''),
            "host": host,
            "sni": str(v.get('sni') or host),
            "fp": str(v.get('fp') or ''),
            "alpn": str(v.get('alpn') or ''),
            "insecure": "0",
        }
    if line.startswith('vless://'):
        u = urllib.parse.urlsplit(line)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        net, host = q.get('type', 'tcp'), q.get('host', '')
        return {
            "name": urllib.parse.unquote(u.fragment) or f"VLESS_{u.hostname}",
            "type": "vless",
            "ip": u.hostname or '',
            "port": str(u.port or ''),
            "uuid": urllib.parse.unquote(u.username or ''),
            "network": net,
            "security": q.get('security', 'none'),
            "path": q.get('serviceName', '') if net == 'grpc' else q.get('path', ''),
            "host": host,
            "sni": q.get('sni') or host,
            "flow": q.get('flow', ''),
            "fp": q.get('fp', ''),
            "pbk": q.get('pbk', ''),
            "sid": q.get('sid', ''),
            "spx": q.get('spx', ''),
            "alpn": q.get('alpn', ''),
            "insecure": "1" if q.get('allowInsecure') == '1' or q.get('insecure') == '1' else "0",
        }
    return None


def make_link(p):
    t = p['type']
    if t == 'vmess':
        v = {
            "v": "2", "ps": p.get('name', ''), "add": p['ip'], "port": p['port'],
            "id": p.get('uuid', ''), "aid": p.get('alterId', '0'), "scy": p.get('scy', 'auto'),
            "net": p.get('network', 'tcp'), "type": "none", "host": p.get('host', ''),
            "path": p.get('path', ''), "tls": "tls" if p.get('security') == 'tls' else "",
            "sni": p.get('sni', ''), "fp": p.get('fp', ''), "alpn": p.get('alpn', ''),
        }
        return 'vmess://' + base64.b64encode(json.dumps(v).encode()).decode()
    if t == 'vless':
        q = {'type': p.get('network', 'tcp'), 'security': p.get('security', 'none')}
        for k in ('sni', 'host', 'fp', 'pbk', 'sid', 'spx', 'flow', 'alpn'):
            if p.get(k):
                q[k] = p[k]
        if p.get('path'):
            q['serviceName' if q['type'] == 'grpc' else 'path'] = p['path']
        return f"vless://{p.get('uuid', '')}@{p['ip']}:{p['port']}?{urllib.parse.urlencode(q)}#{urllib.parse.quote(p.get('name', ''))}"
    auth = f"{urllib.parse.quote(p.get('user', ''))}:{urllib.parse.quote(p.get('pass', ''))}@" if p.get('user') else ''
    return f"{t}://{auth}{p['ip']}:{p['port']}"


def parse_sub(url, with_via=False):
    raw, via = fetch_url_smart(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout_direct=12, timeout_proxy=25, min_size=4)
    txt = raw.decode('utf-8', 'ignore')
    if 'vmess://' not in txt and 'vless://' not in txt and 'socks' not in txt and 'http://' not in txt:
        txt = b64decode_pad(txt)
    out = []
    for line in txt.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            it = parse_link(line)
            if it and valid_proxy(it):
                out.append(it)
                continue
            for b in parse_bulk(line):
                if valid_proxy(b):
                    out.append(b)
        except Exception:
            continue
    return (out, via) if with_via else out


def merge_sub(pd, url, items):
    old = {(p['ip'], p['port'], p.get('uuid', '')): p for p in pd['proxies'] if p.get('sub_url') == url}
    keep = [p for p in pd['proxies'] if p.get('sub_url') != url]
    base = int(time.time() * 1000)
    for i, it in enumerate(items):
        it['sub_url'] = url
        o = old.pop((it['ip'], it['port'], it.get('uuid', '')), None)
        keep.append({
            "id": o['id'] if o else str(base + i),
            **({k: o[k] for k in ('status', 'ping', 'country', 'ip_out', 'tcp') if k in o} if o else {}),
            **it,
        })
    pd['proxies'] = keep
