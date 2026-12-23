import hashlib
import json
import os
import secrets
import threading
import time
import urllib.request

from core.config import DATA_DIR, LICENSE_URL
from core.shell import run
from core.store import load_auth, load_proxy_data, save_auth

_DEVID = None
LIC_ROUTE = {"id": "", "name": "Trực tiếp", "t": 0}
LIC_WINDOW = 6 * 3600
LIC_LOCK = threading.Lock()
LIC_LAST = [0.0]
LIC_REVOKE_MSGS = ('Không tìm thấy tài khoản', 'Bản quyền đang gắn với thiết bị khác')


def license_url():
    u = os.environ.get('KHANH_LICENSE_URL', '').strip()
    if not u:
        try:
            with open(os.path.join(DATA_DIR, 'license_url.txt')) as f:
                u = f.read().strip()
        except Exception:
            u = ''
    u = u or LICENSE_URL
    return u if u.startswith('http') and '...' not in u else ''


def device_id():
    """Mã thiết bị cố định sinh từ MAC thật của router."""
    global _DEVID
    if _DEVID:
        return _DEVID
    p = os.path.join(DATA_DIR, 'device_id.txt')
    try:
        with open(p) as f:
            v = f.read().strip()
        if v:
            _DEVID = v
            return v
    except Exception:
        pass
    mac = ''
    for n in ('br-lan', 'eth0', 'lan', 'wan', 'eth1'):
        try:
            with open(f'/sys/class/net/{n}/address') as f:
                mac = f.read().strip().lower()
            if mac and mac != '00:00:00:00:00:00':
                break
        except Exception:
            mac = ''
    seed = mac or secrets.token_hex(8)
    _DEVID = 'KR-' + hashlib.sha256(('khanh-router|' + seed).encode()).hexdigest()[:12].upper()
    try:
        with open(p, 'w') as f:
            f.write(_DEVID)
    except Exception:
        pass
    return _DEVID


def lic_text(a=None):
    a = a if a is not None else load_auth()
    if not a.get('hash'):
        return 'Chưa có tài khoản'
    lic = str(a.get('license', '0')).strip()
    if lic == '1':
        return 'Vĩnh viễn'
    if not lic or lic == '0':
        return 'Đang chờ duyệt / Chưa có'
    return 'Hạn đến: ' + lic


def is_license_valid(lic):
    if lic == '1':
        return True
    if not lic or lic == '0':
        return False
    try:
        exp_time = time.mktime(time.strptime(lic, "%d/%m/%Y"))
        return time.time() <= exp_time + 86400
    except Exception:
        return False


def _lic_direct(url, body):
    req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/json'})
    r = json.loads(urllib.request.urlopen(req, timeout=10).read())
    return r if isinstance(r, dict) else None


def _lic_via(p, url, body):
    from proxy.parser import proxy_session
    args, done = proxy_session(p)
    try:
        out = run(
            ['curl', '-s', '-L', '-m', '14', *args, '-H', 'Content-Type: application/json',
             '--data-binary', body.decode('utf-8'), url],
            22,
        )
        r = json.loads(out)
        return r if isinstance(r, dict) else None
    finally:
        done()


def gsheet_call(action, user, phone, **extra):
    """Gọi Google Apps Script qua Smart Egress Router:
    Mất mạng chính -> tự dò song song toàn bộ kho Proxy/VPN sống và đi qua server hoạt động tốt nhất.
    """
    url = license_url()
    if not url:
        return {"status": "ok", "license": "1", "offline": True}
    payload = {"action": action, "user": user, "phone": phone, "device": device_id(), **extra}
    try:
        from proxy.smart_egress import EGRESS_STATE, smart_post_json
        r, via = smart_post_json(
            url, payload, timeout_direct=8, timeout_proxy=18, prefer=LIC_ROUTE.get('id', '')
        )
        LIC_ROUTE.update(
            id='' if via == 'Trực tiếp' else EGRESS_STATE.get('proxy_id', ''),
            t=time.time(),
            name=via,
        )
        return r
    except Exception:
        return None


def gsheet_api(action, user, phone):
    r = gsheet_call(action, user, phone)
    return None if r is None else str(r.get("license", "0"))


def lic_eval(a=None):
    """Đánh giá bản quyền cục bộ (không gọi mạng). ok=True mới cho đăng nhập / dùng API."""
    a = a if a is not None else load_auth()
    if not a.get('hash'):
        return {"ok": True, "state": "unreg", "msg": ""}
    if not license_url():
        return {"ok": True, "state": "ok", "msg": "", "license": "1"}
    lic, now = str(a.get('license', '0')).strip(), time.time()
    try:
        chk = float(a.get('lic_checked', 0) or 0)
    except Exception:
        chk = 0
    base = {"license": lic, "checked": int(chk)}
    if lic in ('', '0'):
        return {**base, "ok": False, "state": "pending",
                "msg": "Tài khoản đang chờ Admin duyệt bản quyền. Khi được duyệt, ô đăng nhập sẽ tự hiện."}
    if not is_license_valid(lic):
        return {**base, "ok": False, "state": "expired",
                "msg": f"Bản quyền đã hết hạn ({lic}). Vui lòng liên hệ Admin để gia hạn."}
    age = now - chk
    if chk <= 0 or age > LIC_WINDOW:
        return {**base, "ok": False, "state": "recheck",
                "msg": "Đã quá 6 giờ chưa xác minh bản quyền. Hãy kết nối Internet cho router để xác minh lại."}
    if age < -300:
        # Router OpenWrt không có pin CMOS nên sau khi rút điện cắm lại đồng hồ có thể chạy sau `lic_checked`.
        # Nếu bản quyền đang hợp lệ và đồng hồ chưa kịp đồng bộ NTP, vẫn cho phép vào Web quản trị để xử lý mạng
        # (worker nền sẽ tự đồng bộ giờ & xác minh lại bản quyền ngay khi có mạng).
        try:
            uptime_s = float(open('/proc/uptime').read().split()[0])
        except Exception:
            uptime_s = 0.0
        if uptime_s < 600:
            return {**base, "ok": True, "state": "ok", "msg": "", "clock_unsynced": True, "left": int(LIC_WINDOW)}
        return {**base, "ok": False, "state": "recheck",
                "msg": "Đồng hồ router bị lệch giờ so với lần xác minh trước. Hãy đồng bộ giờ hoặc kết nối Internet để xác minh lại."}
    return {**base, "ok": True, "state": "ok", "msg": "", "left": int(LIC_WINDOW - age)}


def lic_refresh(force=False, gap=20):
    """Hỏi Google Sheet xác minh bản quyền (tự đồng bộ giờ trước nếu đồng hồ bị lệch sau khi cắm điện lại)."""
    if not license_url():
        return None
    if not LIC_LOCK.acquire(False):
        return None
    try:
        if not force and time.time() - LIC_LAST[0] < gap:
            return None
        LIC_LAST[0] = time.time()
        a = load_auth()
        if not a.get('hash'):
            return None
        try:
            from proxy.smart_egress import smart_sync_time
            chk = float(a.get('lic_checked', 0) or 0)
            if time.gmtime().tm_year < 2024 or (chk > 0 and time.time() < chk - 300):
                smart_sync_time(force=True)
        except Exception:
            pass
        r = gsheet_call('check', a['user'], a.get('phone', ''))
        if r is None:
            return False
        if r.get('status') == 'ok':
            lic = str(r.get('license', '0'))
        elif r.get('msg') in LIC_REVOKE_MSGS:
            lic = '0'
        else:
            return False
        a = load_auth()
        a['license'], a['lic_checked'] = lic, int(time.time())
        save_auth(a)
        return True
    finally:
        LIC_LOCK.release()


def lic_status(refresh=False):
    st = lic_eval()
    if st['ok'] or not refresh or st['state'] == 'unreg':
        return st
    r = lic_refresh()
    if r is None:
        return st
    st = lic_eval()
    if r is False and not st['ok'] and st['state'] != 'recheck':
        st = {**st, "net": False,
              "msg": st['msg'] + " (Router chưa kết nối được máy chủ bản quyền, hãy kiểm tra Internet)"}
    return st
