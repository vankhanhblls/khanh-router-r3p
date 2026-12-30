import base64
import json
import os
import random
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from core.config import HOST_RE, IP_RE, PTYPES
from core.shell import pick_free_port, run
from core.store import load_proxy_data, save_proxy_data, valid_proxy

SMART_ROUTE = {"id": "", "name": "Trực tiếp", "t": 0}
_DNS_RESOLVE_CACHE = {}


def b64decode_pad(s):
    try:
        s = s.strip().replace('-', '+').replace('_', '/')
        s += '=' * (-len(s) % 4)
        return base64.b64decode(s).decode('utf-8', errors='ignore')
    except Exception:
        return ""


def _flag(v):
    return str(v).lower() in ('1', 'true', 'yes', 'on')


def build_outbound(p, tag, mux=False, compat=False):
    t, ip, port = p['type'].lower(), p['ip'], int(p['port'])

    if t in ('vmess', 'vless'):
        u = p.get('uuid', p.get('user', ''))
        if t == 'vless':
            user = {"id": u, "encryption": "none"}
            if p.get('flow') and not compat:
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
            tls = {"allowInsecure": True if compat else (_flag(p['insecure']) if 'insecure' in p else True)}
            if sni:
                tls['serverName'] = sni
            if p.get('fp') and not compat:
                tls['fingerprint'] = p['fp']
            if p.get('alpn') and not compat:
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
        sockopt = {"tcpNoDelay": True, "tcpKeepAliveInterval": 30}
        if not compat:
            sockopt["tcpFastOpen"] = True
        ss.setdefault('sockopt', {}).update(sockopt)
        o['streamSettings'] = ss
        if mux and not compat and not p.get('flow') and net not in ('grpc', 'h2', 'http', 'xhttp'):
            o['mux'] = {"enabled": True, "concurrency": 8}
        return o

    u, pw = p.get('user', ''), p.get('pass', '')
    srv = {"address": ip, "port": port}
    if u and pw:
        srv["users"] = [{"user": u, "pass": pw}]
    sockopt = {"tcpNoDelay": True, "tcpKeepAliveInterval": 30}
    if not compat:
        sockopt["tcpFastOpen"] = True
    o = {
        "protocol": 'socks' if 'socks' in t else 'http',
        "tag": tag,
        "settings": {"servers": [srv]},
        "streamSettings": {"sockopt": sockopt},
    }
    if t == 'https':
        o['streamSettings']['security'] = 'tls'
    return o


def _udp_dns_a_query(host, dns_server='1.1.1.1', timeout=1.5):
    """Phân giải bản ghi A (IPv4) trực tiếp qua UDP port 53 (dự phòng khi /etc/resolv.conf lỗi)."""
    try:
        tid = random.randint(1, 65535).to_bytes(2, 'big')
        qname = b''.join(bytes([len(p)]) + p.encode('ascii') for p in host.strip('.').split('.') if p) + b'\x00'
        pkt = tid + b'\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00' + qname + b'\x00\x01\x00\x01'
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        try:
            s.sendto(pkt, (dns_server, 53))
            resp, _ = s.recvfrom(512)
        finally:
            s.close()
        if len(resp) < 12 or resp[:2] != tid:
            return ''
        qd = int.from_bytes(resp[4:6], 'big')
        an = int.from_bytes(resp[6:8], 'big')
        i = 12
        for _ in range(qd):
            while i < len(resp) and resp[i] != 0:
                if resp[i] & 0xC0 == 0xC0:
                    i += 2
                    break
                i += resp[i] + 1
            else:
                i += 1
            i += 4
        for _ in range(an):
            if i >= len(resp):
                break
            if resp[i] & 0xC0 == 0xC0:
                i += 2
            else:
                while i < len(resp) and resp[i] != 0:
                    i += resp[i] + 1
                i += 1
            if i + 10 > len(resp):
                break
            rtype = int.from_bytes(resp[i:i + 2], 'big')
            rdlen = int.from_bytes(resp[i + 8:i + 10], 'big')
            if rtype == 1 and rdlen == 4 and i + 14 <= len(resp):
                return '.'.join(str(b) for b in resp[i + 10:i + 14])
            i += 10 + rdlen
    except Exception:
        pass
    return ''


def resolve_host_ipv4(host):
    """Phân giải tên miền ưu tiên IPv4 (tránh treo IPv6 trên 4G OpenWrt), tự dự phòng DNS 1.1.1.1/8.8.8.8."""
    h = str(host or '').strip()
    if not h:
        return ''
    if IP_RE.match(h):
        return h
    now = time.time()
    cached = _DNS_RESOLVE_CACHE.get(h)
    if cached and cached[0] > now:
        return cached[1]
    ip = ''
    try:
        infos = socket.getaddrinfo(h, None, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            ip = infos[0][4][0]
    except Exception:
        ip = ''
    if not ip:
        for dns_srv in ('1.1.1.1', '8.8.8.8', '9.9.9.9'):
            ip = _udp_dns_a_query(h, dns_srv, timeout=1.5)
            if ip:
                break
    if ip:
        _DNS_RESOLVE_CACHE[h] = (now + 120.0, ip)
    return ip


def tcp_ping(ip, port, to=4.0):
    """Đo độ trễ TCP thực (ưu tiên IPv4, tự dự phòng DNS 1.1.1.1, chỉ tính thời gian bắt tay TCP)."""
    try:
        pt = int(port)
    except Exception:
        return -1
    resolved = resolve_host_ipv4(ip)
    target = resolved or str(ip or '').strip()
    if not target:
        return -1
    t = time.time()
    sock = None
    try:
        if IP_RE.match(target):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(to)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass
            sock.connect((target, pt))
        else:
            sock = socket.create_connection((target, pt), timeout=to)
        return max(1, int((time.time() - t) * 1000))
    except Exception:
        return -1
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def icmp_ping(host, timeout=2):
    """Đo độ trễ ICMP tới máy chủ VPN/Proxy (trả về ms hoặc -1 nếu server chặn ICMP)."""
    target = resolve_host_ipv4(host) or str(host or '').strip()
    if not target or not HOST_RE.match(target):
        return -1
    if not shutil.which('ping'):
        return -1
    try:
        if os.name == 'nt':
            out = run(['ping', '-n', '1', '-w', str(int(timeout * 1000)), target], timeout + 2)
        else:
            out = run(['ping', '-c', '1', '-W', str(max(1, int(timeout))), target], timeout + 2)
        m = re.search(r'time[=<]\s*([0-9]+(?:\.[0-9]+)?)\s*ms', out, re.I)
        if m:
            return max(1, int(round(float(m.group(1)))))
    except Exception:
        pass
    return -1


def tcp_all(ids=None, allow_relay=False):
    """TCP ping tất cả (hoặc danh sách `ids`) server Proxy/VPN trực tiếp qua đường truyền hiện tại."""
    d = load_proxy_data()
    items = [p for p in d['proxies'] if ids is None or p['id'] in ids]
    workers = max(1, min(10, len(items)))
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda p: tcp_ping(p['ip'], p['port'], to=4.0), items))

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
            if m[pid].get('status') != 'Live':
                m[pid]['ping'] = f"{ms}ms"
        elif pid in relay_map and relay_map[pid] >= 0:
            m[pid]['tcp'] = relay_map[pid]
            m[pid]['tcp_via'] = relay_name
        else:
            m[pid]['tcp'] = -1
            m[pid]['tcp_via'] = ''
    save_proxy_data(d)
    return d


def proxy_session(p, force_compat=False, socks_local_dns=False, reuse_running=True):
    """Tạo tunnel cục bộ tạm cho 1 proxy (không đụng dải cổng 10000-29999 của proxy định tuyến).
    - Nếu proxy này ĐANG CHẠY sẵn trong `xray_mgr` (có cổng HTTP nội bộ `127.0.0.1:30000+slot`),
      tái sử dụng ngay lập tức (0ms khởi động, không tốn RAM, đồng nhất 100% với đường hầm đang dùng!).
    - `force_compat=True`: ép dựng outbound tương thích cao (tắt TFO/uTLS/ALPN/flow, bật allowInsecure).
    - `socks_local_dns=True`: dùng `socks5://` thay vì `socks5h://` cho proxy SOCKS5 không hỗ trợ DNS từ xa.
    """
    from proxy.xray_mgr import _optimal_gogc, _test_xray_config, get_running_http_port, xray_bin, xray_cmd

    if reuse_running and not force_compat and not socks_local_dns and p.get('id'):
        live_hp = get_running_http_port(p['id'])
        if live_hp:
            return ['-x', f'http://127.0.0.1:{live_hp}'], (lambda: None)

    t, u, pw, q = p['type'].lower(), p.get('user', ''), p.get('pass', ''), urllib.parse.quote
    eff = dict(p)
    orig_host = str(p.get('ip', '')).strip()
    resolved_ip = resolve_host_ipv4(orig_host)
    if resolved_ip and resolved_ip != orig_host and t != 'https':
        eff['ip'] = resolved_ip
        if t in ('vmess', 'vless'):
            if not eff.get('sni'):
                eff['sni'] = eff.get('host') or orig_host
            if not eff.get('host') and (eff.get('network') or '').lower() in ('ws', 'h2', 'http', 'httpupgrade', 'xhttp'):
                eff['host'] = orig_host

    if t in ('vmess', 'vless'):
        if not xray_bin():
            raise RuntimeError('Chưa cài đặt nhân định tuyến Xray')
        port = pick_free_port(32000, 45000, '127.0.0.1')
        path = f'/tmp/.khanh_tun_{os.getpid()}_{port}.json'
        err_path = f'/tmp/.khanh_tun_{os.getpid()}_{port}.err'

        chosen_conf = None
        last_err = ''
        compat_modes = (True,) if force_compat else (False, True)
        for compat in compat_modes:
            conf = {
                "log": {"loglevel": "error"},
                "policy": {"levels": {"0": {"handshake": 10, "connIdle": 60, "bufferSize": 32}}},
                "inbounds": [{"port": port, "listen": "127.0.0.1", "protocol": "http"}],
                "outbounds": [build_outbound(eff, 'tun', compat=compat)],
            }
            with open(path, 'w') as f:
                json.dump(conf, f)
            ok_t, out_t = _test_xray_config(path)
            if ok_t:
                chosen_conf = conf
                break
            last_err = out_t[-180:] if out_t else 'Cấu hình Xray không tương thích'
        if chosen_conf is None:
            try:
                os.remove(path)
            except Exception:
                pass
            raise RuntimeError(f"Cấu hình VPN không tương thích: {last_err}")

        env = {**os.environ, "GOGC": _optimal_gogc(), "GOMAXPROCS": "4"}
        ef = open(err_path, 'wb')
        proc = subprocess.Popen(
            xray_cmd(path, test=False),
            stdout=ef,
            stderr=ef,
            env=env,
        )
        ef.close()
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
            for fp in (path, err_path):
                try:
                    os.remove(fp)
                except Exception:
                    pass

        if not ready:
            detail = ''
            try:
                with open(err_path, 'r', encoding='utf-8', errors='ignore') as f:
                    detail = ' '.join(f.read().strip().splitlines()[-2:])[:160]
            except Exception:
                pass
            done()
            raise RuntimeError(f"Xray không mở được cổng tunnel cho {p.get('name', p.get('id', ''))}" + (f": {detail}" if detail else ""))

        return ['-x', f'http://127.0.0.1:{port}'], done

    host_use = eff['ip']
    if t.startswith('socks'):
        auth = f"{q(u)}:{q(pw)}@" if (u or pw) else ""
        scheme = ('socks5' if socks_local_dns else 'socks5h') if t == 'socks5' else 'socks4a'
        return ['-x', f"{scheme}://{auth}{host_use}:{p['port']}"], (lambda: None)
    extra = ['--proxy-insecure'] if t == 'https' else []
    if u or pw:
        extra += ['-U', f'{u}:{pw}']
    return (
        ['-x', f"{'https' if t == 'https' else 'http'}://{host_use}:{p['port']}"] + extra,
        (lambda: None),
    )


def smart_proxy_candidates(limit=15, prefer=''):
    try:
        from proxy.smart_egress import discover_alive_proxies
        return discover_alive_proxies(limit=limit, prefer=prefer, include_dead=True)
    except Exception:
        return []


def fetch_url_smart(url, headers=None, timeout_direct=8, timeout_proxy=25, min_size=1, max_size=20000000, prefer='', insecure=False, skip_direct=False):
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
        insecure=insecure,
        skip_direct=skip_direct,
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
            "insecure": "0" if str(v.get('allowInsecure', '')).lower() in ('0', 'false') else "1",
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
            "insecure": "0" if (q.get('allowInsecure') == '0' or q.get('insecure') == '0') else "1",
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


def _extract_sub_items(raw):
    txt = raw.decode('utf-8', 'ignore').lstrip('\ufeff').strip()
    if 'vmess://' not in txt and 'vless://' not in txt and 'socks' not in txt and 'http://' not in txt:
        dec = b64decode_pad(txt)
        if dec:
            txt = dec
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
    return out


def parse_sub(url, with_via=False):
    """Tải và phân tích Link Sub VPN/Proxy.
    - Bật `insecure=True` để tránh lỗi chứng chỉ CA cũ trên OpenWrt 21.02 với các panel sub mới.
    - Khi đang kết nối VPN, `smart_fetch` ưu tiên đi thẳng qua đường hầm VPN đang chạy!
    - Nếu đường đi đầu tiên trả về trang HTML chặn/captive-portal (0 server hợp lệ), tự động thử lại qua VPN/Proxy!
    """
    hdrs = {'User-Agent': 'v2rayNG/1.8.23'}
    raw, via = fetch_url_smart(
        url, headers=hdrs, timeout_direct=10, timeout_proxy=25, min_size=4, insecure=True
    )
    out = _extract_sub_items(raw)
    if not out and via == 'Trực tiếp':
        try:
            raw2, via2 = fetch_url_smart(
                url, headers=hdrs, timeout_direct=10, timeout_proxy=25, min_size=4, insecure=True, skip_direct=True
            )
            out2 = _extract_sub_items(raw2)
            if out2:
                out, via = out2, via2
        except Exception:
            pass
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
