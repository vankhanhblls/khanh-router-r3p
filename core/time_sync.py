"""Đồng bộ thời gian tự động LUÔN ÉP GMT+7 (Asia/Ho_Chi_Minh), hoạt động cả khi SIM 4G KHÔNG CÓ DATA!

5 tầng lấy giờ tự động:
1. Sóng nhà mạng di động (NITZ `AT+CTZU=1` / `AT+CCLK?`) — hoạt động ngay cả khi SIM 4G hết tiền / không có gói data!
2. Cổng miễn phí nhà mạng VN (Zero-Rated HTTP `Date:` header từ viettel.vn / vinaphone.com.vn / mobifone.vn) — không tốn data!
3. Internet trực tiếp (HTTP `Date:` từ 1.1.1.1 / cloudflare / google + NTP nếu có).
4. Xuyên qua VPN / Proxy trong kho (khi SIM 0 đồng chỉ thông mạng qua VLESS/VMess).
5. Tự động lấy giờ thụ động từ trình duyệt khi người dùng mở giao diện quản trị.
"""

import calendar
import email.utils
import os
import socket
import threading
import time

from core.config import TZ_VN, ZONENAME_VN
from core.shell import apply_tz, good, bad, log, read_text, run, run_cmd, uci

TIME_LOCK = threading.Lock()
TIME_STATE = {
    "synced": False,
    "source": "Chưa đồng bộ",
    "last_sync": 0.0,
    "tz": "GMT+7 (Asia/Ho_Chi_Minh)",
}

ZERO_RATED_CARRIER_HOSTS = (
    ('viettel.vn', 80),
    ('myviettel.vn', 80),
    ('vinaphone.com.vn', 80),
    ('mobifone.vn', 80),
    ('vietnamobile.com.vn', 80),
)
DIRECT_HTTP_HOSTS = (
    ('1.1.1.1', 80),
    ('cp.cloudflare.com', 80),
    ('clients3.google.com', 80),
)


def enforce_gmt7():
    """Ép cứng múi giờ GMT+7 (ICT-7 / Asia/Ho_Chi_Minh) ở cả process, /etc/TZ và UCI system."""
    apply_tz(TZ_VN)
    try:
        if os.path.isdir('/etc') and read_text('/etc/TZ') != TZ_VN:
            with open('/etc/TZ', 'w', encoding='utf-8') as f:
                f.write(TZ_VN + '\n')
    except Exception:
        pass
    try:
        cur_tz = uci('get', 'system.@system[0].timezone')
        cur_zn = uci('get', 'system.@system[0].zonename')
        if cur_tz and (cur_tz != TZ_VN or cur_zn != ZONENAME_VN):
            uci('set', f'system.@system[0].timezone={TZ_VN}')
            uci('set', f'system.@system[0].zonename={ZONENAME_VN}')
            uci('commit', 'system')
    except Exception:
        pass


def format_gmt7(epoch=None):
    """Định dạng thời gian chuẩn GMT+7 (không bao giờ sai múi giờ kể cả trên Windows test)."""
    ep = time.time() if epoch is None else float(epoch)
    tm = time.gmtime(ep + 7 * 3600)
    return time.strftime('%H:%M:%S · %d/%m/%Y (GMT+7)', tm)


def set_system_epoch(epoch_utc, source=''):
    """Đặt đồng hồ hệ thống bằng UTC epoch và ép lại GMT+7. Trả về (ok, delta_seconds)."""
    try:
        ep = int(epoch_utc)
    except Exception:
        return False, 0.0
    if not (1700000000 <= ep <= 4102444800):
        return False, 0.0
    before = time.time()
    enforce_gmt7()
    # Thử `date -u -s @epoch` rồi fallback chuẩn busybox `YYYY-MM-DD HH:MM:SS`
    rc_out = run(['date', '-u', '-s', f'@{ep}'], 4)
    if 'invalid' in rc_out.lower() or not rc_out:
        iso = time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ep))
        run(['date', '-u', '-s', iso], 4)
    enforce_gmt7()
    delta = abs(ep - before)
    TIME_STATE.update(synced=True, source=source or 'Tự động', last_sync=time.time())
    return True, delta


def _http_date_raw_tcp(host, port=80, timeout=3.0):
    """Gửi HTTP HEAD tối giản bằng socket thuần để đọc header `Date:` (cực nhanh, không phụ thuộc TLS/giờ hệ thống)."""
    s = None
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.settimeout(timeout)
        req = f"HEAD / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\nUser-Agent: KhanhOS\r\n\r\n"
        s.sendall(req.encode('ascii', 'ignore'))
        buf = b''
        while len(buf) < 2048:
            chunk = s.recv(1024)
            if not chunk:
                break
            buf += chunk
            if b'\r\n\r\n' in buf:
                break
        for line in buf.decode('latin1', 'ignore').splitlines():
            if line.lower().startswith('date:'):
                raw_dt = line.split(':', 1)[1].strip()
                parsed = email.utils.parsedate_tz(raw_dt)
                if parsed:
                    ep = int(email.utils.mktime_tz(parsed))
                    if 1700000000 <= ep <= 4102444800:
                        return ep
    except Exception:
        pass
    finally:
        if s:
            try:
                s.close()
            except Exception:
                pass
    return 0


def _http_date_via_curl_proxy(curl_args):
    """Đọc header `Date:` xuyên qua VPN/Proxy (cho trường hợp SIM 4G 0 đồng chỉ thông qua VPN)."""
    for url in ('http://cp.cloudflare.com/generate_204', 'http://clients3.google.com/generate_204'):
        out = run(['curl', '-sSIk', '-m', '6', *curl_args, url], 8)
        for line in out.splitlines():
            if line.lower().startswith('date:'):
                parsed = email.utils.parsedate_tz(line.split(':', 1)[1].strip())
                if parsed:
                    ep = int(email.utils.mktime_tz(parsed))
                    if 1700000000 <= ep <= 4102444800:
                        return ep
    return 0


def _try_sync_via_modem_nitz():
    """Tầng 1: Lấy giờ trực tiếp từ trạm phát sóng 4G (AT+CCLK?) — HOẠT ĐỘNG KỂ CẢ SIM KHÔNG CÓ DATA!"""
    try:
        from network.lte_modem import modem_get_network_time
        ep, desc = modem_get_network_time()
        if ep:
            ok, delta = set_system_epoch(ep, f'Sóng trạm 4G ({desc})')
            if ok:
                return True, delta, TIME_STATE['source']
    except Exception:
        pass
    return False, 0.0, ''


def _try_sync_via_carriers():
    """Tầng 2: Lấy giờ từ cổng miễn phí nhà mạng VN (zero-rated HTTP Date — hoạt động khi SIM không có gói data)."""
    for host, port in ZERO_RATED_CARRIER_HOSTS:
        ep = _http_date_raw_tcp(host, port, timeout=2.5)
        if ep:
            ok, delta = set_system_epoch(ep, f'Cổng nhà mạng ({host})')
            if ok:
                return True, delta, TIME_STATE['source']
    return False, 0.0, ''


def _try_sync_via_direct_net():
    """Tầng 3: Lấy giờ trực tiếp qua Internet (HTTP Date từ 1.1.1.1 / Cloudflare / Google)."""
    for host, port in DIRECT_HTTP_HOSTS:
        ep = _http_date_raw_tcp(host, port, timeout=2.5)
        if ep:
            ok, delta = set_system_epoch(ep, f'Internet ({host})')
            if ok:
                return True, delta, TIME_STATE['source']
    return False, 0.0, ''


def _try_sync_via_vpn():
    """Tầng 4: Lấy giờ xuyên qua VPN/Proxy trong kho (khi SIM 0 đồng chỉ thông qua VPN)."""
    try:
        from core.store import load_proxy_data
        from proxy.parser import proxy_session
        pd = load_proxy_data()
        cands = sorted(
            pd.get('proxies', []),
            key=lambda x: (0 if x.get('status') == 'Live' else 1, x.get('tcp') if (x.get('tcp') or -1) >= 0 else 99999),
        )[:5]
        for p in cands:
            # Tạm cho phép bỏ qua kiểm tra chứng chỉ nếu đồng hồ đang bị sai năm
            p_copy = dict(p, insecure=True)
            args, cleanup = proxy_session(p_copy)
            if not args:
                continue
            try:
                ep = _http_date_via_curl_proxy(args)
                if ep:
                    ok, delta = set_system_epoch(ep, f"Qua VPN ({p.get('name', 'VPN')})")
                    if ok:
                        return True, delta, TIME_STATE['source']
            finally:
                cleanup()
    except Exception:
        pass
    return False, 0.0, ''


def auto_sync_time(force=False):
    """Chạy đồng bộ giờ GMT+7 qua đủ 4 tầng mạng/trạm sóng (không cần tương tác người dùng)."""
    with TIME_LOCK:
        enforce_gmt7()
        now = time.time()
        if not force and TIME_STATE['synced'] and (now - TIME_STATE['last_sync'] < 600) and time.gmtime(now).tm_year >= 2024:
            return True, 0.0, TIME_STATE['source']

        # Thử nhanh theo thứ tự: Internet trực tiếp -> Sóng trạm 4G NITZ -> Cổng nhà mạng 0đ -> Xuyên qua VPN
        for fn in (_try_sync_via_direct_net, _try_sync_via_modem_nitz, _try_sync_via_carriers, _try_sync_via_vpn):
            ok, delta, src = fn()
            if ok:
                log(f"[TimeSync] Đồng bộ GMT+7 thành công qua: {src}")
                return True, delta, src
        return False, 0.0, ''


def sync_from_browser(epoch_utc, force=False):
    """Tầng 5: Đồng bộ thụ động từ trình duyệt (chỉ ghi khi chưa đồng bộ mạng hoặc đồng hồ lệch > 60s)."""
    try:
        ep = int(epoch_utc)
    except Exception:
        return False
    if not (1700000000 <= ep <= 4102444800):
        return False
    enforce_gmt7()
    now = time.time()
    need = force or (not TIME_STATE['synced']) or (time.gmtime(now).tm_year < 2024) or (abs(ep - now) > 60)
    if not need:
        return False
    ok, delta = set_system_epoch(ep, 'Thiết bị truy cập (GMT+7)')
    if ok and delta > 30:
        try:
            from proxy.engine import apply_all
            threading.Thread(target=lambda: apply_all(force=False), daemon=True).start()
        except Exception:
            pass
    return ok


def act_time_sync(d):
    """Đồng bộ giờ thủ công hoặc tự động từ giao diện (luôn ép GMT+7)."""
    ts = d.get('ts')
    if ts:
        ok = sync_from_browser(ts, force=True)
        return good(f"Đã đồng bộ giờ GMT+7: {format_gmt7()}") if ok else bad("Thời gian không hợp lệ")
    ok, _, src = auto_sync_time(force=True)
    if ok:
        return good(f"Đã đồng bộ giờ GMT+7 qua {src}: {format_gmt7()}")
    return bad("Chưa lấy được giờ từ mạng/trạm 4G — hãy bấm Đồng bộ theo thiết bị này")
