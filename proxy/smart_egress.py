"""Bộ định tuyến thông minh cho các dịch vụ nội bộ của Router (Smart Egress Router).

Khi mạng chính (WAN) bị mất Internet hoặc bị chặn, mọi dịch vụ hệ thống:
- Cập nhật phần mềm (OTA Update)
- Tailscale (tìm đường hầm đi nhờ)
- Bản quyền / Google Sheet (đăng nhập, đăng ký, quên mật khẩu, đẩy IP Tailscale, cảnh báo)
- Tải Link Sub Proxy/VPN
- Gửi thông báo Telegram
- Đồng bộ giờ hệ thống (HTTP Date fallback khi mất NTP)
- Đo tốc độ mạng (Speedtest) & cài gói opkg/apk

sẽ TỰ ĐỘNG bỏ qua thời gian treo chờ WAN chết, dò song song TOÀN BỘ kho Proxy/VPN,
chọn Proxy/VPN đang sống thực sự (kiểm tra kết nối HTTP đầu-cuối) để đi qua đó,
và tự ghi nhớ đường đang hoạt động tốt nhất.
"""

import email.utils
import json
import os
import random
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from core.shell import log, pick_free_port, run
from core.store import load_proxy_data

EGRESS_LOCK = threading.Lock()
EGRESS_STATE = {
    "wan_ok": None,       # True / False / None (chưa kiểm tra)
    "wan_t": 0.0,         # Thời điểm kiểm tra WAN gần nhất
    "wan_ms": -1,
    "proxy_id": "",       # ID của Proxy/VPN vừa hoạt động thành công
    "proxy_name": "",
    "via": "Trực tiếp",
    "via_t": 0.0,
    "alive_count": 0,
    "total_count": 0,
    "last_probe": 0.0,
    "time_via": "",
}

DIRECT_PROBE_TARGETS = (('1.1.1.1', 443), ('8.8.8.8', 443))
VERIFY_URLS = (
    'http://connectivitycheck.gstatic.com/generate_204',
    'https://www.cloudflare.com/cdn-cgi/trace',
    'http://cp.cloudflare.com/generate_204',
)
IP_CHECK_ENDPOINTS = (
    ('cf-trace-ip', 'https://1.1.1.1/cdn-cgi/trace'),
    ('cf-trace', 'http://www.cloudflare.com/cdn-cgi/trace'),
    ('ip-api', 'http://ip-api.com/json/'),
    ('ipwho', 'https://ipwho.is/'),
    ('ipinfo', 'https://ipinfo.io/json'),
    ('ipify', 'http://api.ipify.org?format=json'),
)

_CC_NAMES = {
    'VN': 'Vietnam', 'SG': 'Singapore', 'JP': 'Japan', 'KR': 'South Korea',
    'HK': 'Hong Kong', 'TW': 'Taiwan', 'US': 'United States', 'GB': 'United Kingdom',
    'DE': 'Germany', 'NL': 'Netherlands', 'FR': 'France', 'AU': 'Australia',
    'TH': 'Thailand', 'ID': 'Indonesia', 'MY': 'Malaysia', 'IN': 'India',
    'CA': 'Canada', 'RU': 'Russia',
}


def wan_direct_healthy(force=False, ttl=20.0):
    """Kiểm tra nhanh (<= 2.5s) xem WAN chính có ra Internet trực tiếp được không.
    Có cache `ttl` giây để khi WAN chết, mọi tính năng chuyển sang Proxy/VPN NGAY LẬP TỨC
    mà không phải chờ timeout 12-20 giây mỗi lần gọi.
    """
    now = time.time()
    if not force and EGRESS_STATE['wan_ok'] is not None and (now - EGRESS_STATE['wan_t']) < ttl:
        return bool(EGRESS_STATE['wan_ok'])

    ok = False
    ms = -1
    for host, port in DIRECT_PROBE_TARGETS:
        t0 = time.time()
        try:
            with socket.create_connection((host, port), timeout=2.2):
                ok = True
                ms = int((time.time() - t0) * 1000)
                break
        except Exception:
            continue

    EGRESS_STATE['wan_ok'] = ok
    EGRESS_STATE['wan_t'] = now
    EGRESS_STATE['wan_ms'] = ms
    return ok


def mark_wan_failed():
    EGRESS_STATE['wan_ok'] = False
    EGRESS_STATE['wan_t'] = time.time()
    EGRESS_STATE['wan_ms'] = -1


def mark_route_success(px=None):
    now = time.time()
    if px is None:
        EGRESS_STATE.update(
            wan_ok=True,
            wan_t=now,
            via='Trực tiếp',
            via_t=now,
        )
    else:
        name = px.get('name') or px['id']
        EGRESS_STATE.update(
            proxy_id=px['id'],
            proxy_name=name,
            via=f"Proxy/VPN: {name}",
            via_t=now,
        )


def _ordered_all_proxies(prefer=''):
    """Sắp xếp TOÀN BỘ kho Proxy/VPN theo thứ tự ưu tiên (KHÔNG cắt cụt ở 2 hay 10 server)."""
    from proxy.engine import used_ids
    from proxy.xray_mgr import get_running_proxy_ids

    pd = load_proxy_data()
    pm = {x['id']: x for x in pd['proxies']}
    s = pd['settings']

    priority = (
        [prefer, EGRESS_STATE.get('proxy_id'), s.get('global_proxy')]
        + sorted(get_running_proxy_ids())
        + sorted(used_ids(pd))
        + list(s.get('failover', []))
    )

    seen = set()
    ordered = []
    # Ưu tiên các server chưa bị đánh dấu Die trước
    for pid in priority:
        if pid and pid in pm and pid not in seen:
            seen.add(pid)
            ordered.append(pm[pid])

    rest_alive = [x for x in pd['proxies'] if x['id'] not in seen and x.get('status') != 'Die' and x.get('tcp', 0) != -1]
    rest_alive.sort(key=lambda p: p['tcp'] if isinstance(p.get('tcp'), int) and p['tcp'] >= 0 else 9999)
    for x in rest_alive:
        seen.add(x['id'])
        ordered.append(x)

    # Giữ lại cả các server từng bị đánh dấu Die/timeout ở cuối danh sách (phòng khi đã sống lại!)
    for x in pd['proxies']:
        if x['id'] not in seen:
            seen.add(x['id'])
            ordered.append(x)

    return ordered


def discover_alive_proxies(limit=15, prefer='', timeout=2.2, include_dead=True):
    """Dò song song TCP trên TOÀN BỘ kho Proxy/VPN để tìm nhanh mọi server đang phản hồi.
    Trả về danh sách proxy phản hồi TCP, sắp theo ưu tiên (server đang dùng/vừa chạy tốt -> ping thấp nhất).
    """
    from proxy.parser import tcp_ping

    all_px = _ordered_all_proxies(prefer=prefer)
    EGRESS_STATE['total_count'] = len(all_px)
    if not all_px:
        EGRESS_STATE['alive_count'] = 0
        return []

    if not include_dead:
        cands = [p for p in all_px if p.get('status') != 'Die' and p.get('tcp', 0) != -1]
        if not cands:
            cands = all_px
    else:
        cands = all_px

    # Tạo rank ưu tiên ban đầu
    rank = {p['id']: idx for idx, p in enumerate(cands)}
    top_priority = {
        x for x in (prefer, EGRESS_STATE.get('proxy_id')) if x
    }

    workers = max(1, min(24, len(cands)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        pings = list(ex.map(lambda p: tcp_ping(p['ip'], p['port'], timeout), cands))

    alive = []
    for p, ms in zip(cands, pings):
        if ms >= 0:
            alive.append((p, ms))

    EGRESS_STATE['alive_count'] = len(alive)
    EGRESS_STATE['last_probe'] = time.time()

    # Sắp xếp: ưu tiên server đang ưu tiên/vừa chạy tốt (nếu TCP sống), sau đó theo ping thấp nhất
    alive.sort(key=lambda item: (0 if item[0]['id'] in top_priority else 1, item[1], rank.get(item[0]['id'], 9999)))
    return [p for p, _ in alive[:limit]]


def _build_curl_headers(headers):
    h_args = []
    for k, v in (headers or {}).items():
        h_args += ['-H', f'{k}: {v}']
    return h_args


def _exec_curl_request(url, method='GET', body_bytes=None, headers=None, proxy_args=None, timeout=15, min_size=0, max_size=20000000, insecure=False):
    """Thực thi HTTP/HTTPS qua curl, trả về (ok, status_code, body_bytes, hdr_text, err)."""
    import tempfile
    td = '/tmp' if os.path.isdir('/tmp') else tempfile.gettempdir()
    tmp_body = os.path.join(td, f'.khanh_eb_{os.getpid()}_{random.randint(10000, 99999)}')
    tmp_hdr = os.path.join(td, f'.khanh_eh_{os.getpid()}_{random.randint(10000, 99999)}')
    tmp_in = None
    try:
        cmd = ['curl', '-sSL', '-m', str(timeout), '-D', tmp_hdr, '-o', tmp_body, '-w', '%{http_code}']
        if insecure:
            cmd.append('-k')
        if method == 'HEAD':
            cmd.append('-I')
        elif method == 'POST':
            # KHÔNG dùng '-X POST' kèm '-L' vì Google Apps Script trả 302 Redirect sang URL chỉ nhận GET
            # (dùng -X POST sẽ ép curl gửi POST vào trang redirect và bị Google trả 405 Method Not Allowed!)
            if body_bytes is None:
                cmd += ['--data', '']
        elif method != 'GET':
            cmd += ['-X', method]
        cmd += _build_curl_headers(headers)
        if proxy_args:
            cmd += list(proxy_args)
        if body_bytes is not None:
            tmp_in = os.path.join(td, f'.khanh_ei_{os.getpid()}_{random.randint(10000, 99999)}')
            with open(tmp_in, 'wb') as f:
                f.write(body_bytes)
            cmd += ['--data-binary', f'@{tmp_in}']
        cmd.append(url)

        code_s = run(cmd, timeout + 8).strip()[-3:]
        code = int(code_s) if code_s.isdigit() else 0
        if not (200 <= code < 400):
            return False, code, b'', '', f'HTTP {code}'

        hdr_text = ''
        if os.path.exists(tmp_hdr):
            with open(tmp_hdr, 'r', encoding='utf-8', errors='ignore') as f:
                hdr_text = f.read()

        data = b''
        if method != 'HEAD' and os.path.exists(tmp_body):
            sz = os.path.getsize(tmp_body)
            if not (min_size <= sz <= max_size):
                return False, code, b'', hdr_text, f'Kích thước phản hồi không hợp lệ ({sz} bytes)'
            with open(tmp_body, 'rb') as f:
                data = f.read()

        return True, code, data, hdr_text, ''
    except Exception as e:
        return False, 0, b'', '', str(e)
    finally:
        for fp in (tmp_body, tmp_hdr, tmp_in):
            if fp:
                try:
                    os.remove(fp)
                except Exception:
                    pass


def _exec_urllib_direct(url, method='GET', body_bytes=None, headers=None, timeout=10, min_size=0, max_size=20000000):
    try:
        req = urllib.request.Request(url, data=body_bytes, headers=dict(headers or {}), method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code = getattr(r, 'status', 200)
            hdr_text = str(r.headers)
            data = b'' if method == 'HEAD' else r.read(max_size + 1)
            if method != 'HEAD' and not (min_size <= len(data) <= max_size):
                return False, code, b'', hdr_text, f'Kích thước không hợp lệ ({len(data)})'
            return True, code, data, hdr_text, ''
    except Exception as e:
        return False, 0, b'', '', str(e)


def smart_fetch(
    url,
    method='GET',
    body=None,
    headers=None,
    timeout_direct=8,
    timeout_proxy=22,
    min_size=0,
    max_size=20000000,
    prefer='',
    want_headers=False,
    max_proxies=12,
    insecure=False,
    skip_direct=False,
):
    """Tải/Gửi HTTP/HTTPS thông minh:
    - Nếu router ĐANG KẾT NỐI VPN (có cổng HTTP nội bộ `127.0.0.1:30000+slot`): ưu tiên đi NGAY qua đường hầm VPN đang chạy!
    - Nếu chưa bật VPN và WAN chính đang sống: thử trực tiếp trước, thất bại -> dò song song toàn bộ Proxy/VPN sống.
    - Nếu WAN chính đang mất mạng: đi THẲNG qua Proxy/VPN sống nhanh nhất!
    Trả về `(data, via)` hoặc `(data, via, headers_text)` nếu `want_headers=True`.
    """
    from proxy.parser import proxy_session
    from proxy.xray_mgr import get_active_local_http_proxy

    hdrs = dict(headers or {})
    hdrs.setdefault('User-Agent', 'Mozilla/5.0')
    body_bytes = body.encode('utf-8') if isinstance(body, str) else body
    has_curl = bool(shutil.which('curl'))

    direct_ok = (not skip_direct) and wan_direct_healthy()
    routes = []
    tried_ids = set()

    # Ưu tiên #1: Nếu VPN toàn hệ thống ĐANG CHẠY -> dùng ngay cổng HTTP nội bộ của đường hầm đang sống!
    if has_curl:
        live_pid, live_hp = get_active_local_http_proxy()
        if live_pid and live_hp:
            pm_live = {p['id']: p for p in load_proxy_data()['proxies']}
            routes.append(('live_vpn', (live_pid, live_hp, pm_live.get(live_pid))))
            tried_ids.add(live_pid)

    if direct_ok:
        routes.append(('direct', None))

    # Thử trước proxy vừa thành công gần nhất (không tốn thời gian dò lại)
    quick_ids = [x for x in (prefer, EGRESS_STATE.get('proxy_id')) if x]
    if quick_ids:
        pm = {p['id']: p for p in load_proxy_data()['proxies']}
        for qid in quick_ids:
            if qid in pm and qid not in tried_ids:
                routes.append(('proxy', pm[qid]))
                tried_ids.add(qid)

    def _run_route(kind, px):
        if kind == 'live_vpn':
            _, hp, _ = px
            return _exec_curl_request(
                url, method, body_bytes, hdrs, ['-x', f'http://127.0.0.1:{hp}'], timeout_proxy, min_size, max_size, insecure=insecure
            )
        if kind == 'direct':
            if has_curl:
                ok, code, data, hdr_text, err = _exec_curl_request(
                    url, method, body_bytes, hdrs, None, timeout_direct, min_size, max_size, insecure=insecure
                )
                if ok:
                    return ok, code, data, hdr_text, err
            return _exec_urllib_direct(url, method, body_bytes, hdrs, timeout_direct, min_size, max_size)
        if not has_curl:
            return False, 0, b'', '', 'Thiếu curl'
        done = (lambda: None)
        try:
            p_args, done = proxy_session(px)
            return _exec_curl_request(url, method, body_bytes, hdrs, p_args, timeout_proxy, min_size, max_size, insecure=insecure)
        except Exception as e:
            return False, 0, b'', '', str(e)
        finally:
            done()

    last_err = 'Không thể kết nối mạng trực tiếp và không có Proxy/VPN nào hoạt động'

    # Vòng 1: Thử đường nhanh (VPN đang chạy -> direct nếu WAN sống -> proxy vừa thành công)
    for kind, px in routes:
        ok, _, data, hdr_text, err = _run_route(kind, px)
        if ok:
            if kind == 'live_vpn':
                lpid, _, lpx = px
                if lpx:
                    mark_route_success(lpx)
                via = f"VPN đang chạy: {(lpx or {}).get('name', lpid)}"
            elif kind == 'direct':
                mark_route_success(None)
                via = 'Trực tiếp'
            else:
                mark_route_success(px)
                via = f"Proxy/VPN: {px.get('name', px['id'])}"
            return (data, via, hdr_text) if want_headers else (data, via)
        if kind == 'direct':
            mark_wan_failed()
        last_err = err or last_err

    # Vòng 2: Dò song song TOÀN BỘ kho Proxy/VPN và thử lần lượt các server phản hồi TCP
    if has_curl:
        alive_proxies = discover_alive_proxies(limit=max_proxies, prefer=prefer, include_dead=True)
        # Nếu TCP ping không thấy server nào (ví dụ WAN DNS chết khiến server dạng tên miền ping fail),
        # vẫn thử danh sách server ưu tiên/Live trong kho để không bỏ sót!
        if not alive_proxies:
            alive_proxies = _ordered_all_proxies(prefer=prefer)[:max_proxies]
        for px in alive_proxies:
            if px['id'] in tried_ids:
                continue
            tried_ids.add(px['id'])
            ok, _, data, hdr_text, err = _run_route('proxy', px)
            if ok:
                mark_route_success(px)
                via = f"Proxy/VPN: {px.get('name', px['id'])}"
                return (data, via, hdr_text) if want_headers else (data, via)
            last_err = err or last_err

    # Vòng 3: Nếu ban đầu bỏ qua direct vì cache WAN chết (và không ép skip_direct), thử lại direct 1 lần cuối
    if not skip_direct and not direct_ok:
        ok, _, data, hdr_text, err = _run_route('direct', None)
        if ok:
            mark_route_success(None)
            return (data, 'Trực tiếp', hdr_text) if want_headers else (data, 'Trực tiếp')
        last_err = err or last_err

    raise RuntimeError(last_err)


def smart_post_json(url, payload, timeout_direct=8, timeout_proxy=18, prefer=''):
    """Gửi JSON POST qua Smart Egress (dùng cho Google Sheet License/Alert/Tailscale)."""
    body = json.dumps(payload).encode('utf-8')
    data, via = smart_fetch(
        url,
        method='POST',
        body=body,
        headers={'Content-Type': 'application/json'},
        timeout_direct=timeout_direct,
        timeout_proxy=timeout_proxy,
        min_size=2,
        prefer=prefer,
    )
    obj = json.loads(data.decode('utf-8', 'ignore'))
    if not isinstance(obj, dict):
        raise RuntimeError('Phản hồi JSON không hợp lệ')
    return obj, via


def smart_post_form(url, form_dict, timeout_direct=8, timeout_proxy=15, prefer=''):
    """Gửi Form POST qua Smart Egress (dùng cho Telegram Bot API)."""
    body = urllib.parse.urlencode(form_dict).encode('utf-8')
    return smart_fetch(
        url,
        method='POST',
        body=body,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        timeout_direct=timeout_direct,
        timeout_proxy=timeout_proxy,
        min_size=2,
        prefer=prefer,
    )


def verify_proxy_e2e(px, timeout=10):
    """Kiểm tra 1 Proxy/VPN có thực sự ra được Internet (HTTP đầu-cuối) hay không."""
    from proxy.parser import proxy_session

    if not shutil.which('curl'):
        return False, -1
    done = (lambda: None)
    try:
        p_args, done = proxy_session(px)
        t0 = time.time()
        for url in VERIFY_URLS:
            ok, code, _, _, _ = _exec_curl_request(url, 'GET', None, {'User-Agent': 'krouter'}, p_args, timeout=timeout)
            if ok and 200 <= code < 400:
                return True, int((time.time() - t0) * 1000)
        return False, -1
    except Exception:
        return False, -1
    finally:
        done()


def probe_best_egress_proxy(max_test=8):
    """Dò song song toàn bộ kho Proxy/VPN và tìm ra server thực sự ra được Internet nhanh nhất."""
    alive = discover_alive_proxies(limit=max(12, max_test), include_dead=True)
    tested = []
    winner = None
    for px in alive[:max_test]:
        ok, ms = verify_proxy_e2e(px, timeout=8)
        tested.append({"id": px['id'], "name": px.get('name', px['id']), "ok": ok, "ms": ms})
        if ok and winner is None:
            winner = px
            mark_route_success(px)
            break
    return winner, alive, tested


def _proxy_session_via_relay(target_p, relay_p):
    """Tạo tunnel Xray cục bộ nối `target_p` đi xuyên qua `relay_p` (dialerProxy)."""
    from proxy.parser import build_outbound
    from proxy.xray_mgr import xray_bin, xray_cmd

    if not xray_bin():
        raise RuntimeError('Chưa cài xray-core')
    port = pick_free_port(32000, 45000, '127.0.0.1')
    path = f'/tmp/.khanh_relay_{os.getpid()}_{port}.json'
    target_ob = build_outbound(target_p, 'target')
    ss = target_ob.setdefault('streamSettings', {})
    ss.setdefault('sockopt', {})['dialerProxy'] = 'relay'
    relay_ob = build_outbound(relay_p, 'relay')
    conf = {
        "log": {"loglevel": "none"},
        "inbounds": [{"port": port, "listen": "127.0.0.1", "protocol": "http"}],
        "outbounds": [target_ob, relay_ob],
    }
    with open(path, 'w') as f:
        json.dump(conf, f)
    proc = subprocess.Popen(
        xray_cmd(path, test=False),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "GOGC": "20"},
    )
    ready = False
    for _ in range(45):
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
        raise RuntimeError('Xray relay tunnel không khởi động được')

    return ['-x', f'http://127.0.0.1:{port}'], done


def _measure_edge_rtt_ms(args):
    """Đo độ trễ thực (Real Delay giống v2rayNG / Shadowrocket) tới edge gần nhất
    bằng `time_starttransfer` của curl — ưu tiên IP trực tiếp `1.1.1.1` (không lệ thuộc DNS)
    và hỗ trợ cả HTTP lẫn HTTPS (cho proxy chỉ mở CONNECT).
    """
    probes = (
        ['http://cp.cloudflare.com/generate_204'],
        ['http://www.gstatic.com/generate_204'],
        ['-k', 'https://1.1.1.1/cdn-cgi/trace'],
        ['-k', 'https://cp.cloudflare.com/generate_204'],
    )
    for pr in probes:
        out = run(['curl', '-s', '-o', '/dev/null', '-m', '10', '-w', '%{http_code} %{time_starttransfer}', *args, *pr], 13)
        parts = out.strip().split()
        if len(parts) >= 2 and parts[0].isdigit() and 200 <= int(parts[0]) < 400:
            try:
                sec = float(parts[1].replace(',', '.'))
                if 0.001 <= sec < 15.0:
                    return max(1, int(sec * 1000))
            except Exception:
                pass
    return 0


def _probe_ip_over_curl_args(args, check_dns=False):
    """Kiểm tra kết nối đường hầm VPN/Proxy: đo ping thật (edge RTT) + lấy IP thoát & Quốc gia.
    Mặc định `check_dns=False` (chỉ test thông đường hầm + ping, không tốn thời gian gọi EDNS).
    Ngay cả khi mọi API địa lý bị giới hạn tốc độ (429), nếu probe edge thông vẫn xác nhận VPN Live!
    """
    import secrets

    info = {}
    fallback_ping = 0
    dns_ip, dns_geo = '', ''

    # 1. Đo ping thực tới edge trước (nhanh, ưu tiên 1.1.1.1 không phụ thuộc DNS)
    edge_ms = _measure_edge_rtt_ms(args)

    # 2. Lấy IP thoát & Quốc gia
    for kind, url in IP_CHECK_ENDPOINTS:
        t0 = time.time()
        extra = ['-k'] if url.startswith('https://') else []
        res = run(['curl', '-s', '-L', '-m', '9', *extra, *args, url], 12)
        fallback_ping = int((time.time() - t0) * 1000)
        if not res:
            continue
        if kind in ('cf-trace', 'cf-trace-ip'):
            kv = {}
            for ln in res.splitlines():
                if '=' in ln:
                    k, v = ln.split('=', 1)
                    kv[k.strip()] = v.strip()
            if kv.get('ip'):
                loc = kv.get('loc', '').upper()
                info = {"ip": kv['ip'], "country": _CC_NAMES.get(loc, loc or 'N/A')}
                break
            continue
        try:
            j = json.loads(res)
        except Exception:
            continue
        if not isinstance(j, dict):
            continue
        if kind == 'ip-api' and j.get('status') == 'success' and j.get('query'):
            info = {"ip": j.get('query', ''), "country": j.get('country', 'N/A')}
            break
        if kind == 'ipwho' and j.get('success') is True and j.get('ip'):
            info = {"ip": j.get('ip', ''), "country": j.get('country', 'N/A')}
            break
        if kind == 'ipinfo' and j.get('ip'):
            cc = str(j.get('country', '')).upper()
            info = {"ip": j.get('ip', ''), "country": _CC_NAMES.get(cc, cc or 'N/A')}
            break
        if kind == 'ipify' and j.get('ip'):
            info = {"ip": j.get('ip', ''), "country": 'Online'}
            break

    # Nếu chưa đo được edge_ms ở bước 1 nhưng IP API thành công -> thử đo lại edge_ms
    if edge_ms <= 0 and info.get('ip'):
        edge_ms = _measure_edge_rtt_ms(args)

    # Nếu IP API bị chặn/429 nhưng edge_ms > 0 -> đường hầm VPN vẫn THÔNG thực sự!
    if not info.get('ip') and edge_ms > 0:
        info = {"ip": "", "country": "Online", "tunnel_ok": True}

    ping = edge_ms if edge_ms > 0 else fallback_ping
    if check_dns and (info.get('ip') or info.get('tunnel_ok')):
        try:
            dj = json.loads(
                run(['curl', '-s', '-m', '5', *args, f"http://{secrets.token_hex(6)}.edns.ip-api.com/json"], 8)
            ).get('dns', {})
            dns_ip, dns_geo = str(dj.get('ip', '')), str(dj.get('geo', ''))
        except Exception:
            pass
    return info, ping, dns_ip, dns_geo


def _ordered_relay_candidates(exclude_id='', preferred_ids=None, limit=8):
    """Lập danh sách ứng viên Proxy/VPN relay sống theo thứ tự ưu tiên:
    1) Proxy đã xác minh sống gần nhất (EGRESS_STATE['proxy_id'])
    2) Các proxy trong `preferred_ids` (ví dụ vừa TCP-ping trực tiếp thành công)
    3) Các proxy đang mang trạng thái `Live`
    4) Các proxy còn lại dò được bằng `discover_alive_proxies()`
    """
    d = load_proxy_data()
    by_id = {p['id']: p for p in d.get('proxies', []) if p.get('id') and p['id'] != exclude_id}
    out = []
    seen = set()

    def add_id(pid):
        if pid and pid in by_id and pid not in seen:
            seen.add(pid)
            out.append(by_id[pid])

    add_id(EGRESS_STATE.get('proxy_id', ''))
    for pid in (preferred_ids or []):
        add_id(pid)

    live_list = [p for p in by_id.values() if p.get('status') == 'Live']
    live_list.sort(key=lambda x: (x.get('tcp') if isinstance(x.get('tcp'), int) and x['tcp'] >= 0 else 99999))
    for p in live_list:
        add_id(p['id'])

    for p in discover_alive_proxies(limit=max(limit + 2, 10), include_dead=True):
        add_id(p.get('id', ''))
        if len(out) >= limit:
            break
    return out[:limit]


def open_relay_http_tunnel(relay_p):
    """Mở 1 cổng HTTP proxy cục bộ trỏ qua `relay_p` để phục vụ TCP ping (CONNECT) hoặc kiểm tra xuyên relay.
    Trả về `(host, port, auth_header, cleanup_fn)`.
    """
    from proxy.parser import build_outbound
    from proxy.xray_mgr import xray_bin, xray_cmd
    import base64

    t = relay_p['type'].lower()
    if t == 'http':
        u, pw = relay_p.get('user', ''), relay_p.get('pass', '')
        auth_h = ''
        if u and pw:
            tok = base64.b64encode(f'{u}:{pw}'.encode()).decode()
            auth_h = f'Proxy-Authorization: Basic {tok}\r\n'
        return relay_p['ip'], int(relay_p['port']), auth_h, (lambda: None)

    if not xray_bin():
        raise RuntimeError('Chưa cài xray-core')
    port = pick_free_port(32000, 45000, '127.0.0.1')
    path = f'/tmp/.khanh_tcpr_{os.getpid()}_{port}.json'
    conf = {
        "log": {"loglevel": "none"},
        "inbounds": [{"port": port, "listen": "127.0.0.1", "protocol": "http"}],
        "outbounds": [build_outbound(relay_p, 'relay')],
    }
    with open(path, 'w') as f:
        json.dump(conf, f)
    proc = subprocess.Popen(
        xray_cmd(path, test=False),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "GOGC": "20"},
    )
    for _ in range(35):
        if proc.poll() is not None:
            break
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                break
        except Exception:
            time.sleep(0.15)

    def cleanup():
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

    return '127.0.0.1', port, '', cleanup


def tcp_ping_via_http_proxy(target_ip, target_port, proxy_host, proxy_port, auth_header='', timeout=4.0):
    """Đo độ trễ TCP handshake tới `(target_ip, target_port)` đi xuyên qua HTTP CONNECT relay."""
    t0 = time.time()
    s = None
    try:
        s = socket.create_connection((proxy_host, int(proxy_port)), timeout=timeout)
        s.settimeout(timeout)
        host_port = f"{target_ip}:{int(target_port)}"
        req = f"CONNECT {host_port} HTTP/1.1\r\nHost: {host_port}\r\n{auth_header}\r\n"
        s.sendall(req.encode('ascii', 'ignore'))
        resp = b''
        while b'\r\n' not in resp and len(resp) < 1024:
            chunk = s.recv(512)
            if not chunk:
                break
            resp += chunk
        first = resp.split(b'\r\n', 1)[0].decode('ascii', 'ignore')
        if ' 200' in first:
            return int((time.time() - t0) * 1000)
        return -1
    except Exception:
        return -1
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def tcp_ping_batch_via_relay(failed_items, direct_alive_ids=None, max_relays=4):
    """Khi WAN mất mạng hoặc 1 số server lỗi TCP ping trực tiếp:
    tự động tìm 1 Proxy/VPN đang sống, mở 1 tunnel relay duy nhất và TCP ping song song toàn bộ server bị lỗi qua đó!
    Trả về `(results_by_id, relay_name)`.
    """
    if not failed_items:
        return {}, ''
    relays = _ordered_relay_candidates(preferred_ids=direct_alive_ids, limit=max_relays + 2)
    if not relays:
        return {}, ''

    for relay in relays[:max_relays]:
        cleanup = (lambda: None)
        try:
            ph, pp, ah, cleanup = open_relay_http_tunnel(relay)
            # Xác minh relay này thực sự thông ra ngoài được trước khi ping hàng loạt
            probe_ok = (
                tcp_ping_via_http_proxy('1.1.1.1', 443, ph, pp, ah, timeout=3.5) >= 0
                or tcp_ping_via_http_proxy('8.8.8.8', 53, ph, pp, ah, timeout=3.5) >= 0
            )
            if not probe_ok:
                continue

            mark_route_success(relay)
            rname = relay.get('name', relay['id'])
            targets = [p for p in failed_items if p['id'] != relay['id']]
            if not targets:
                return {}, rname

            with ThreadPoolExecutor(16) as ex:
                ms_list = list(ex.map(
                    lambda p: tcp_ping_via_http_proxy(p['ip'], p['port'], ph, pp, ah, timeout=4.0),
                    targets,
                ))
            res_map = {p['id']: ms for p, ms in zip(targets, ms_list)}
            return res_map, rname
        except Exception:
            continue
        finally:
            cleanup()
    return {}, ''


def check_proxy_multi_endpoint(p, check_dns=False):
    """Kiểm tra trực tiếp TCP, ICMP và kết nối đường hầm VPN/Proxy (IP thoát + ping thật).
    LUÔN kiểm tra thẳng qua kết nối mạng hiện tại — KHÔNG mượn proxy/VPN khác làm relay!
    Tự thử chế độ tương thích (`compat=True` cho VLESS/VMess hoặc `socks5://` cho SOCKS5)
    khi TCP đã mở nhưng lần thử đầu bị chặn bởi TFO/uTLS/ATYP để tránh báo lỗi giả.
    """
    from proxy.parser import icmp_ping, proxy_session, resolve_host_ipv4, tcp_ping

    host = str(p.get('ip', '')).strip()
    port = p.get('port', '')
    ptype = str(p.get('type', '')).lower()
    resolved_ip = resolve_host_ipv4(host)
    tcp_ms = tcp_ping(resolved_ip or host, port, to=4.0)
    icmp_ms = icmp_ping(resolved_ip or host, timeout=2) if tcp_ms >= 0 else -1

    info, ping, dns_ip, dns_geo = {}, 0, '', ''
    sess_err = ''
    done = (lambda: None)
    try:
        args, done = proxy_session(p)
        info, ping, dns_ip, dns_geo = _probe_ip_over_curl_args(args, check_dns=check_dns)
    except Exception as e:
        sess_err = str(e)
    finally:
        done()

    # Nếu cổng TCP đã mở mà đường hầm lần đầu chưa phản hồi -> thử tự động phương án tương thích!
    if tcp_ms >= 0 and not (info.get('ip') or info.get('tunnel_ok')):
        retry_kw = None
        if ptype in ('vmess', 'vless'):
            retry_kw = {'force_compat': True}
        elif ptype == 'socks5':
            retry_kw = {'socks_local_dns': True}
        if retry_kw:
            done2 = (lambda: None)
            try:
                args2, done2 = proxy_session(p, **retry_kw)
                info2, ping2, dns_ip2, dns_geo2 = _probe_ip_over_curl_args(args2, check_dns=check_dns)
                if info2.get('ip') or info2.get('tunnel_ok'):
                    info, ping, dns_ip, dns_geo = info2, ping2, dns_ip2, dns_geo2
                    sess_err = ''
            except Exception:
                pass
            finally:
                done2()

    if info.get('ip') or info.get('tunnel_ok'):
        country = info.get('country', 'N/A')
        ip_out = info.get('ip') or resolved_ip or host
        match = bool(dns_geo and country and country.lower() in dns_geo.lower())
        eff_ping = ping if ping > 0 else (tcp_ms if tcp_ms > 0 else 1)
        return {
            "ok": True,
            "ip_out": ip_out,
            "country": country,
            "ping": f"{eff_ping}ms",
            "tcp": tcp_ms if tcp_ms >= 0 else eff_ping,
            "icmp": icmp_ms,
            "dns_ip": dns_ip,
            "dns_geo": dns_geo,
            "dns_match": match,
            "via_relay": "",
            "error": "",
        }

    if not resolved_ip and host:
        reason = f"Không phân giải được tên miền máy chủ ({host})"
    elif tcp_ms < 0:
        reason = f"Không kết nối được cổng TCP {host}:{port} (kiểm tra mạng 4G/WAN hoặc máy chủ đang tắt)"
    elif sess_err:
        reason = sess_err
    else:
        reason = f"TCP mở ({tcp_ms}ms) nhưng đường hầm VPN/Proxy không phản hồi (kiểm tra UUID, mật khẩu, SNI hoặc TLS)"

    return {
        "ok": False,
        "tcp": tcp_ms,
        "icmp": icmp_ms,
        "wan_down": not wan_direct_healthy(),
        "error": reason,
    }


def smart_sync_time(force=False):
    """Đồng bộ giờ hệ thống từ HTTP Date header (tự đi qua Proxy/VPN nếu mất mạng chính/NTP).
    Cực kỳ quan trọng khi router khởi động lúc mất mạng chính để chứng chỉ TLS không bị lỗi lệch giờ!
    """
    now = time.time()
    # Chỉ ép chạy nếu giờ bị sai nghiêm trọng (trước năm 2024) hoặc khi được yêu cầu
    if not force and time.gmtime(now).tm_year >= 2024:
        return False, ''

    for url in ('http://connectivitycheck.gstatic.com/generate_204', 'http://cp.cloudflare.com/generate_204'):
        try:
            _, via, hdrs = smart_fetch(url, method='HEAD', timeout_direct=5, timeout_proxy=12, want_headers=True)
            for line in hdrs.splitlines():
                if line.lower().startswith('date:'):
                    dt = email.utils.parsedate_to_datetime(line.split(':', 1)[1].strip())
                    ts = int(dt.timestamp())
                    if ts > 1700000000 and (force or abs(ts - time.time()) > 60):
                        run(['date', '-u', '-s', time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ts))], 8)
                        EGRESS_STATE['time_via'] = via
                        log(f"Đã đồng bộ giờ hệ thống qua {via}")
                        return True, via
        except Exception:
            continue
    return False, ''


def open_temp_http_proxy():
    """Mở tạm 1 cổng HTTP proxy cục bộ trỏ qua Proxy/VPN đang sống để cho opkg/apk sử dụng khi WAN mất mạng.
    Trả về `(proxy_url, cleanup_fn)` hoặc `('', noop)` nếu không tìm được proxy sống.
    """
    from proxy.parser import build_outbound
    from proxy.xray_mgr import xray_bin, xray_cmd

    winner, _, _ = probe_best_egress_proxy(max_test=6)
    if not winner:
        return '', (lambda: None)

    t = winner['type'].lower()
    u, pw = winner.get('user', ''), winner.get('pass', '')
    q = urllib.parse.quote
    if t in ('http', 'https'):
        auth = f"{q(u)}:{q(pw)}@" if u and pw else ''
        return f"{t}://{auth}{winner['ip']}:{winner['port']}", (lambda: None)

    if not xray_bin():
        if t == 'socks5':
            auth = f"{q(u)}:{q(pw)}@" if u and pw else ''
            return f"socks5h://{auth}{winner['ip']}:{winner['port']}", (lambda: None)
        return '', (lambda: None)

    port = pick_free_port(36000, 45000, '127.0.0.1')
    path = f'/tmp/.khanh_opkg_tun_{port}.json'
    conf = {
        "log": {"loglevel": "none"},
        "inbounds": [{"port": port, "listen": "127.0.0.1", "protocol": "http"}],
        "outbounds": [build_outbound(winner, 'opkg_out')],
    }
    with open(path, 'w') as f:
        json.dump(conf, f)
    proc = subprocess.Popen(
        xray_cmd(path, test=False),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env={**os.environ, "GOGC": "20"},
    )
    for _ in range(30):
        if proc.poll() is not None:
            break
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=0.25):
                break
        except Exception:
            time.sleep(0.15)

    def cleanup():
        try:
            proc.kill()
        except Exception:
            pass
        try:
            os.remove(path)
        except Exception:
            pass

    return f'http://127.0.0.1:{port}', cleanup
